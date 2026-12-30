#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#import "PlaybackPanel.h"
#import "StructureSave.h"

extern void ShowAtomLensInstaller(void);
extern BOOL AtomLensInstallationBusy(void);
extern void RefreshAtomLensInstallerLanguage(void);

static NSString *const AtomLensLanguageKey = @"AtomLensInterfaceLanguage";

NSString *AtomLensText(NSString *zh, NSString *en) {
    return [[NSUserDefaults.standardUserDefaults stringForKey:AtomLensLanguageKey] isEqualToString:@"en"] ? en : zh;
}

static NSString *AtomLensTabShortcut(NSEvent *event) {
    if (event.type != NSEventTypeKeyDown) return nil;
    NSEventModifierFlags flags = event.modifierFlags & (NSEventModifierFlagCommand |
        NSEventModifierFlagControl | NSEventModifierFlagShift | NSEventModifierFlagOption | NSEventModifierFlagFunction);
    NSString *key = event.charactersIgnoringModifiers.lowercaseString;
    if (flags == NSEventModifierFlagCommand) {
        if ([key isEqual:@"t"]) return @"new";
        if ([key isEqual:@"w"]) return @"close";
        if (key.length == 1 && [@"123456789" containsString:key]) return key;
    } else if (flags == (NSEventModifierFlagCommand | NSEventModifierFlagShift)) {
        if ([key isEqual:@"t"]) return @"reopen";
        if ([key isEqual:@"a"]) return @"search";
        if ([key isEqual:@"l"]) return @"fold";
    } else if ([key isEqual:@"\t"] || [key isEqual:@"\x19"]) { // AppKit backtab
        if (flags == NSEventModifierFlagControl) return @"next";
        if (flags == (NSEventModifierFlagControl | NSEventModifierFlagShift)) return @"previous";
    }
    return nil;
}

// Cache the empty space between tabs and tools. Waiting for a JavaScript
// mouseDown callback loses the original event on quick drags.
@interface AtomLensWebView : WKWebView
@property NSRect dragArea;
@property NSEvent *titlebarPress;
@property (copy) void (^openTrajectories)(NSArray<NSString *> *paths);
@end

@implementation AtomLensWebView
- (BOOL)performDragOperation:(id<NSDraggingInfo>)sender {
    // Finder supplies file URLs only during a user drop. Route compressed
    // trajectories through the same seekable worker used by File > Open.
    if (self.openTrajectories && !sender.draggingSource) {
        NSArray<NSURL *> *urls = [sender.draggingPasteboard readObjectsForClasses:@[NSURL.class]
            options:@{NSPasteboardURLReadingFileURLsOnlyKey:@YES}];
        NSMutableArray<NSString *> *paths = [NSMutableArray array];
        BOOL compressed = NO;
        for (NSURL *url in urls) {
            if (!url.isFileURL || !url.path.isAbsolutePath) return [super performDragOperation:sender];
            NSString *name = url.lastPathComponent.lowercaseString;
            if ([name hasSuffix:@".xyz.gz"] || [name hasSuffix:@".extxyz.gz"] ||
                [name hasSuffix:@".lammpstrj.gz"] || [name hasSuffix:@".dump.gz"]) compressed = YES;
            [paths addObject:url.path];
        }
        if (compressed) {
            self.openTrajectories(paths);
            return YES;
        }
    }
    return [super performDragOperation:sender];
}
- (void)mouseDown:(NSEvent *)event {
    self.titlebarPress = nil; // WindowServer may have consumed the last mouseUp.
    NSPoint point = [self convertPoint:event.locationInWindow fromView:nil];
    if (!NSPointInRect(point, self.dragArea) || (self.window.styleMask & NSWindowStyleMaskFullScreen)) {
        [super mouseDown:event];
        return;
    }
    [self evaluateJavaScript:@"window.atomLensDismissTools?.()" completionHandler:nil];
    if (event.clickCount == 2) {
        NSString *action = [NSUserDefaults.standardUserDefaults stringForKey:@"AppleActionOnDoubleClick"];
        if ([action isEqual:@"Minimize"]) [self.window performMiniaturize:nil];
        else if (![action isEqual:@"None"]) [self.window performZoom:nil];
    } else {
        self.titlebarPress = event;
        [self.window performWindowDragWithEvent:event];
    }
}
- (void)mouseDragged:(NSEvent *)event {
    if (!self.titlebarPress) { [super mouseDragged:event]; return; }
    // Normally WindowServer handles the drag. For events delivered directly
    // to the view, keep the pointer anchored to the same point in the window.
    NSPoint cursor = [self.window convertPointToScreen:event.locationInWindow];
    NSPoint anchor = self.titlebarPress.locationInWindow;
    [self.window setFrameOrigin:NSMakePoint(cursor.x - anchor.x, cursor.y - anchor.y)];
}
- (void)mouseUp:(NSEvent *)event {
    if (self.titlebarPress) self.titlebarPress = nil;
    else [super mouseUp:event];
}
@end

@interface AtomLensDesktop : NSObject <NSApplicationDelegate, NSWindowDelegate, NSMenuItemValidation, WKScriptMessageHandler, WKNavigationDelegate, WKUIDelegate>
@property NSWindow *window;
@property id tabShortcutMonitor;
@property AtomLensWebView *web;
@property NSPopover *playbackPopover;
@property NSTask *backend;
@property NSPipe *input;
@property NSURL *baseURL;
@property NSArray<NSString *> *pendingFiles;
@property NSString *pendingCommand;
@property BOOL waitingForDocument;
@property BOOL presented;
@property BOOL ready;
@property BOOL updateInProgress;
@property AtomLensStructureSaves *structureSaves;
@property dispatch_queue_t structureQueue;
@end

@implementation AtomLensDesktop
- (void)releaseStructureSaves {
    if (!self.structureQueue) return;
    dispatch_sync(self.structureQueue, ^{ [self.structureSaves cancelAll]; });
    self.structureSaves = nil;
    self.structureQueue = nil;
}
- (void)structureRequest:(NSDictionary *)body {
    if (!self.structureQueue) {
        self.structureQueue = dispatch_queue_create("org.atom-lens.structure-saves", DISPATCH_QUEUE_SERIAL);
        self.structureSaves = [AtomLensStructureSaves new];
    }
    AtomLensStructureSaves *saves = self.structureSaves;
    NSString *action = body[@"action"];
    id identifier = body[@"id"];
    if ([action isEqualToString:@"structureBegin"]) {
        NSString *name = body[@"name"];
        NSNumber *size = body[@"size"];
        if (![AtomLensStructureSaves validName:name byteCount:size]) {
            [self respond:identifier value:@{@"error":AtomLensText(@"无效的结构文件名", @"Invalid structure filename.")}];
            return;
        }
        NSSavePanel *panel = [NSSavePanel savePanel];
        panel.nameFieldStringValue = name;
        panel.extensionHidden = NO;
        [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse response) {
            if (saves != self.structureSaves) return;
            if (response != NSModalResponseOK) {
                [self respond:identifier value:@{@"cancelled":@YES}];
                return;
            }
            NSURL *target = panel.URL;
            dispatch_async(self.structureQueue, ^{
                NSDictionary *result = [saves begin:target name:name byteCount:size];
                dispatch_async(dispatch_get_main_queue(), ^{
                    if (saves == self.structureSaves) [self respond:identifier value:result];
                });
            });
        }];
        return;
    }
    dispatch_async(self.structureQueue, ^{
        @autoreleasepool {
            NSDictionary *result = [saves process:action request:body];
            if (identifier) dispatch_async(dispatch_get_main_queue(), ^{
                if (saves == self.structureSaves) [self respond:identifier value:result];
            });
        }
    });
}
- (void)showAboutAtomLens:(id)sender {
    [self runWorkspaceCommand:@"window.atomLensAbout?.()"];
}
- (BOOL)canUseTabActions {
    return self.ready && self.presented && self.web && NSApp.keyWindow == self.window && !self.updateInProgress &&
        !self.window.attachedSheet && !NSApp.modalWindow && !self.playbackPopover.shown;
}
- (void)dispatchTabAction:(NSString *)action {
    if (![self canUseTabActions]) return;
    AtomLensWebView *source = self.web;
    // Only an explicit false for Close Tab means there are no tabs left.
    // A missing bridge, failed script or callback from an old window must not close it.
    [source callAsyncJavaScript:
        @"const selector = CSS.supports('selector(:modal)') ? 'dialog:modal' : 'dialog[open]';"
         "if (document.querySelector(selector) || Array.from(document.querySelectorAll('iframe')).some("
         "f => f.getClientRects().length && f.contentDocument?.querySelector(selector))) return false;"
         "const handled = await window.atomLensTabAction?.(action);"
         "return action === 'close' && handled === false;"
        arguments:@{@"action":action} inFrame:nil inContentWorld:WKContentWorld.pageWorld
        completionHandler:^(id shouldClose, NSError *error) {
            if (!error && [shouldClose isEqual:@YES] && self.web == source && [self canUseTabActions])
                [self.window performClose:nil];
        }];
}
- (void)installTabShortcuts {
    // AppKit may offer key equivalents to the menu before the WKWebView or window.
    // Consume them once, only in our own workspace. Never observe other apps.
    __weak AtomLensDesktop *owner = self;
    self.tabShortcutMonitor = [NSEvent addLocalMonitorForEventsMatchingMask:NSEventMaskKeyDown handler:^NSEvent *(NSEvent *event) {
        NSWindow *workspace = owner.window;
        if (!workspace || NSApp.keyWindow != workspace || (event.window && event.window != workspace)) return event;
        NSString *action = AtomLensTabShortcut(event);
        if (!action) return event;
        if (!event.isARepeat) [owner dispatchTabAction:action];
        return nil;
    }];
}
- (BOOL)validateMenuItem:(NSMenuItem *)item {
    if (item.action != @selector(performTabMenu:)) return YES;
    if ([item.representedObject isEqual:@"close"] && NSApp.keyWindow && NSApp.keyWindow != self.window)
        return !NSApp.modalWindow && !NSApp.keyWindow.sheetParent;
    return [self canUseTabActions];
}
- (void)performTabMenu:(NSMenuItem *)item {
    NSEvent *event = NSApp.currentEvent;
    if (event.type == NSEventTypeKeyDown && event.isARepeat) return;
    if ([item.representedObject isEqual:@"close"] && NSApp.keyWindow != self.window) {
        [NSApp.keyWindow performClose:item];
        return;
    }
    [self dispatchTabAction:item.representedObject];
}
- (void)addTabAction:(NSString *)action to:(NSMenu *)menu title:(NSString *)title
                 key:(NSString *)key modifiers:(NSEventModifierFlags)modifiers {
    NSMenuItem *item = [menu addItemWithTitle:title action:@selector(performTabMenu:) keyEquivalent:key];
    item.keyEquivalentModifierMask = modifiers;
    item.representedObject = action;
    item.target = self;
}
- (void)createMenus {
    NSMenu *bar = [NSMenu new];
    NSMenuItem *application = [NSMenuItem new]; [bar addItem:application];
    NSMenu *appMenu = [NSMenu new]; application.submenu = appMenu;
    [appMenu addItemWithTitle:AtomLensText(@"关于 Atom Lens", @"About Atom Lens") action:@selector(showAboutAtomLens:) keyEquivalent:@""];
    [appMenu addItemWithTitle:AtomLensText(@"检查更新…", @"Check for Updates…") action:@selector(checkForUpdates:) keyEquivalent:@""];
    [appMenu addItemWithTitle:AtomLensText(@"插件管理…", @"Manage Plugins…") action:@selector(showPlugins:) keyEquivalent:@","];
    [appMenu addItem:[NSMenuItem separatorItem]];
    [appMenu addItemWithTitle:AtomLensText(@"退出 Atom Lens", @"Quit Atom Lens") action:@selector(terminate:) keyEquivalent:@"q"];
    NSMenuItem *file = [NSMenuItem new]; [bar addItem:file]; file.submenu = [[NSMenu alloc] initWithTitle:AtomLensText(@"文件", @"File")];
    [self addTabAction:@"new" to:file.submenu title:AtomLensText(@"新建标签页", @"New Tab") key:@"t" modifiers:NSEventModifierFlagCommand];
    [file.submenu addItemWithTitle:AtomLensText(@"打开…", @"Open…") action:@selector(openDocument:) keyEquivalent:@"o"];
    [file.submenu addItemWithTitle:AtomLensText(@"服务器…", @"Servers…") action:@selector(showServers:) keyEquivalent:@"k"];
    [file.submenu addItem:[NSMenuItem separatorItem]];
    [self addTabAction:@"close" to:file.submenu title:AtomLensText(@"关闭标签页", @"Close Tab") key:@"w" modifiers:NSEventModifierFlagCommand];
    [file.submenu addItemWithTitle:AtomLensText(@"关闭窗口", @"Close Window") action:@selector(performClose:) keyEquivalent:@""];
    [file.submenu addItem:[NSMenuItem separatorItem]];
    NSMenuItem *capture = [file.submenu addItemWithTitle:AtomLensText(@"截取窗口…", @"Save Window Screenshot…")
        action:@selector(captureWindow:) keyEquivalent:@"s"];
    capture.keyEquivalentModifierMask = NSEventModifierFlagCommand | NSEventModifierFlagShift;
    NSMenuItem *edit = [NSMenuItem new]; [bar addItem:edit]; edit.submenu = [[NSMenu alloc] initWithTitle:AtomLensText(@"编辑", @"Edit")];
    for (NSArray *item in @[@[@"撤销",@"Undo",@"undo:",@"z"],@[@"剪切",@"Cut",@"cut:",@"x"],@[@"拷贝",@"Copy",@"copy:",@"c"],@[@"粘贴",@"Paste",@"paste:",@"v"],@[@"全选",@"Select All",@"selectAll:",@"a"]]) {
        [edit.submenu addItemWithTitle:AtomLensText(item[0], item[1]) action:NSSelectorFromString(item[2]) keyEquivalent:item[3]];
    }
    NSMenuItem *tabs = [bar addItemWithTitle:AtomLensText(@"标签页", @"Tabs") action:nil keyEquivalent:@""];
    tabs.submenu = [[NSMenu alloc] initWithTitle:tabs.title];
    NSEventModifierFlags commandShift = NSEventModifierFlagCommand | NSEventModifierFlagShift;
    [self addTabAction:@"reopen" to:tabs.submenu title:AtomLensText(@"重新打开关闭的标签页", @"Reopen Closed Tab") key:@"t" modifiers:commandShift];
    [self addTabAction:@"search" to:tabs.submenu title:AtomLensText(@"搜索标签页…", @"Search Tabs…") key:@"a" modifiers:commandShift];
    [tabs.submenu addItem:[NSMenuItem separatorItem]];
    [self addTabAction:@"next" to:tabs.submenu title:AtomLensText(@"下一个标签页", @"Next Tab") key:@"\t" modifiers:NSEventModifierFlagControl];
    [self addTabAction:@"previous" to:tabs.submenu title:AtomLensText(@"上一个标签页", @"Previous Tab") key:@"\t" modifiers:NSEventModifierFlagControl | NSEventModifierFlagShift];
    [tabs.submenu addItem:[NSMenuItem separatorItem]];
    [self addTabAction:@"vertical" to:tabs.submenu title:AtomLensText(@"切换垂直标签页", @"Toggle Vertical Tabs") key:@"" modifiers:0];
    [self addTabAction:@"fold" to:tabs.submenu title:AtomLensText(@"展开或收起侧栏", @"Expand or Collapse Sidebar") key:@"l" modifiers:commandShift];
    NSMenuItem *help = [bar addItemWithTitle:AtomLensText(@"帮助", @"Help") action:nil keyEquivalent:@""];
    help.submenu = [[NSMenu alloc] initWithTitle:help.title];
    [help.submenu addItemWithTitle:AtomLensText(@"使用教程", @"Getting Started") action:@selector(showGuide:) keyEquivalent:@""];
    NSApp.mainMenu = bar;
}
- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
    [self createMenus];
    self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 1160, 780)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskFullSizeContentView
        backing:NSBackingStoreBuffered defer:NO];
    self.window.title = @"Atom Lens"; self.window.minSize = NSMakeSize(620, 440);
    self.window.tabbingMode = NSWindowTabbingModeDisallowed;
    [self installTabShortcuts];
    self.window.sharingType = NSWindowSharingReadOnly;
    self.window.titlebarAppearsTransparent = YES;
    self.window.titleVisibility = NSWindowTitleHidden;
    // AppKit places the real traffic lights on the same baseline as the web tabs.
    self.window.titlebarSeparatorStyle = NSTitlebarSeparatorStyleNone;
    self.window.toolbarStyle = NSWindowToolbarStyleUnifiedCompact;
    self.window.toolbar = [[NSToolbar alloc] initWithIdentifier:@"AtomLensWorkspace"];
    self.window.delegate = self;
    self.window.releasedWhenClosed = NO;
    [self.window center];
    // Start Python while WebKit prepares its processes. Do not navigate through a splash page.
    [self startBackend];
    [self prepareWorkspace];
}
- (void)prepareWorkspace {
    if (!self.window || self.web) return;
    WKWebViewConfiguration *configuration = [WKWebViewConfiguration new];
    configuration.websiteDataStore = WKWebsiteDataStore.nonPersistentDataStore;
    [configuration.userContentController addScriptMessageHandler:self name:@"atomLens"];
    self.web = [[AtomLensWebView alloc] initWithFrame:self.window.contentView.bounds configuration:configuration];
    __weak AtomLensDesktop *owner = self;
    self.web.openTrajectories = ^(NSArray<NSString *> *paths) { [owner deliverFiles:paths]; };
    self.web.translatesAutoresizingMaskIntoConstraints = NO;
    self.web.navigationDelegate = self; self.web.UIDelegate = self;
    [self.window.contentView addSubview:self.web];
    // Give the empty web view focus before AppKit can pick the first
    // toolbar button. Space should control the trajectory on first open.
    [self.window makeFirstResponder:self.web];
    NSView *layout = self.window.contentView;
    [NSLayoutConstraint activateConstraints:@[
        [self.web.topAnchor constraintEqualToAnchor:layout.topAnchor],
        [self.web.bottomAnchor constraintEqualToAnchor:layout.bottomAnchor],
        [self.web.leadingAnchor constraintEqualToAnchor:layout.leadingAnchor],
        [self.web.trailingAnchor constraintEqualToAnchor:layout.trailingAnchor],
    ]];
    [self.window.contentView layoutSubtreeIfNeeded];
    if (self.baseURL) [self.web loadRequest:[NSURLRequest requestWithURL:self.baseURL]];
    // A failed script or unavailable runtime must not leave an invisible app.
    [self schedulePresentationAfter:6];
}
- (void)schedulePresentationAfter:(NSTimeInterval)delay {
    __weak WKWebView *source = self.web;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(delay*NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
        if (source && self.web == source && !self.presented) [self presentWorkspace];
    });
}
- (void)presentWorkspace {
    if (!self.web || self.presented) return;
    self.presented = YES;
    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    [self refreshTitlebar];
    if (self.pendingCommand) {
        [self.web evaluateJavaScript:self.pendingCommand completionHandler:nil];
        self.pendingCommand = nil;
    }
}
- (BOOL)applicationShouldHandleReopen:(NSApplication *)sender hasVisibleWindows:(BOOL)flag {
    if (!self.web) [self prepareWorkspace];
    else if (self.presented) {
        if (self.window.miniaturized) [self.window deminiaturize:nil];
        [self.window makeKeyAndOrderFront:nil];
    }
    return NO;
}
- (BOOL)windowShouldClose:(NSWindow *)sender {
    if (self.updateInProgress) { NSBeep(); return NO; }
    return YES;
}
- (void)windowWillClose:(NSNotification *)notification {
    if (notification.object != self.window) return;
    [self releaseStructureSaves];
    // Closing discards the document UI, decoded frames and WebGL contexts.
    // The loopback host and the user's existing SSH connections remain warm.
    [self.playbackPopover close]; self.playbackPopover = nil;
    self.presented = self.ready = self.waitingForDocument = NO;
    self.pendingFiles = nil; self.pendingCommand = nil;
    [self.web.configuration.userContentController removeScriptMessageHandlerForName:@"atomLens"];
    self.web.navigationDelegate = nil; self.web.UIDelegate = nil;
    [self.web stopLoading]; [self.web removeFromSuperview]; self.web = nil;
}
- (NSDictionary *)titlebarMetrics {
    NSButton *zoom = [self.window standardWindowButton:NSWindowZoomButton];
    if (!zoom || (self.window.styleMask & NSWindowStyleMaskFullScreen)) {
        return @{@"left":@10, @"height":@38};
    }
    NSRect button = [zoom convertRect:zoom.bounds toView:self.web];
    return @{@"left":@(ceil(NSMaxX(button)) + 18),
             @"height":@(MAX(36, round(2 * NSMidY(button))))};
}
- (void)refreshTitlebar {
    [self.web callAsyncJavaScript:@"window.atomLensTitlebar?.(metrics)"
        arguments:@{@"metrics":[self titlebarMetrics]} inFrame:nil
        inContentWorld:WKContentWorld.pageWorld completionHandler:nil];
}
- (void)windowDidEnterFullScreen:(NSNotification *)notification { [self refreshTitlebar]; }
- (void)windowDidExitFullScreen:(NSNotification *)notification { [self refreshTitlebar]; }
- (void)startBackend {
    NSString *resources = NSBundle.mainBundle.resourcePath;
    self.backend = [NSTask new]; self.input = [NSPipe pipe]; NSPipe *output = [NSPipe pipe];
    self.backend.executableURL = [NSURL fileURLWithPath:[resources stringByAppendingPathComponent:@"python/bin/python3"]];
    self.backend.arguments = @[@"-I", @"-B", @"-u", [resources stringByAppendingPathComponent:@"native/desktop_host.py"]];
    NSMutableDictionary *environment = [NSProcessInfo.processInfo.environment mutableCopy];
    [environment removeObjectForKey:@"PYTHONHOME"]; [environment removeObjectForKey:@"PYTHONPATH"];
    environment[@"PYTHONDONTWRITEBYTECODE"] = @"1"; environment[@"PYTHONUTF8"] = @"1";
    environment[@"PATH"] = [@"/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:" stringByAppendingString:environment[@"PATH"] ?: @""];
    self.backend.environment = environment;
    self.backend.standardInput = self.input; self.backend.standardOutput = output;
    self.backend.standardError = [NSFileHandle fileHandleWithStandardError];
    NSError *error = nil;
    if (![self.backend launchAndReturnError:&error]) { [self showError:error.localizedDescription]; return; }
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        NSMutableData *line = [NSMutableData new];
        while (line.length < 4096) {
            NSData *byte = [output.fileHandleForReading readDataOfLength:1];
            if (!byte.length || ((const char *)byte.bytes)[0] == '\n') break;
            [line appendData:byte];
        }
        NSString *address = [[NSString alloc] initWithData:line encoding:NSUTF8StringEncoding];
        dispatch_async(dispatch_get_main_queue(), ^{
            NSURL *url = [NSURL URLWithString:address ?: @""];
            if (![url.host isEqualToString:@"127.0.0.1"] || ![url.scheme isEqualToString:@"http"] || !url.port) {
                [self showError:AtomLensText(@"内置运行环境未能启动。请重新打开 Atom Lens。", @"The bundled runtime did not start. Reopen Atom Lens.")]; return;
            }
            self.baseURL = url;
            [self.web loadRequest:[NSURLRequest requestWithURL:url]];
        });
    });
}
- (void)showError:(NSString *)message {
    if (self.web) [self presentWorkspace];
    else [self.window makeKeyAndOrderFront:nil];
    NSAlert *alert = [NSAlert new]; alert.messageText = @"Atom Lens";
    alert.informativeText = message; [alert beginSheetModalForWindow:self.window completionHandler:nil];
}
- (void)respond:(id)identifier value:(NSDictionary *)value {
    NSData *json = [NSJSONSerialization dataWithJSONObject:@[identifier ?: @0, value] options:0 error:nil];
    NSString *payload = [[NSString alloc] initWithData:json encoding:NSUTF8StringEncoding];
    [self.web evaluateJavaScript:[NSString stringWithFormat:@"window.atomLensNativeResult(...%@)", payload] completionHandler:nil];
}
- (void)openPanelAt:(NSString *)directory completion:(void (^)(NSArray<NSString *> *))completion {
    NSOpenPanel *panel = [NSOpenPanel openPanel]; panel.canChooseDirectories = YES;
    panel.allowsMultipleSelection = YES; panel.prompt = AtomLensText(@"打开", @"Open");
    BOOL isDirectory = NO;
    if ([directory isKindOfClass:NSString.class] && directory.isAbsolutePath &&
        [NSFileManager.defaultManager fileExistsAtPath:directory isDirectory:&isDirectory] && isDirectory) {
        panel.directoryURL = [NSURL fileURLWithPath:directory isDirectory:YES];
    }
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse response) {
        NSMutableArray *paths = [NSMutableArray new];
        if (response == NSModalResponseOK) for (NSURL *url in panel.URLs) [paths addObject:url.path];
        completion(paths);
    }];
}
- (void)deliverFiles:(NSArray<NSString *> *)paths {
    if (!paths.count) return;
    if (!self.ready) {
        self.pendingFiles = [(self.pendingFiles ?: @[]) arrayByAddingObjectsFromArray:paths];
        [self prepareWorkspace];
        return;
    }
    if (self.window.miniaturized) [self.window deminiaturize:nil];
    if (self.presented) [self.window makeKeyAndOrderFront:nil];
    else self.waitingForDocument = YES;
    NSString *json = [[NSString alloc] initWithData:[NSJSONSerialization dataWithJSONObject:paths options:0 error:nil] encoding:NSUTF8StringEncoding];
    [self.web evaluateJavaScript:[NSString stringWithFormat:@"window.atomLensOpenPaths(%@)", json] completionHandler:nil];
}
- (void)runWorkspaceCommand:(NSString *)command {
    if (!self.presented || !self.ready) {
        self.pendingCommand = command;
        [self prepareWorkspace];
        return;
    }
    [self.web evaluateJavaScript:command completionHandler:nil];
}
- (void)openDocument:(id)sender { [self runWorkspaceCommand:@"window.atomLensOpenLocal?.()"]; }
- (void)showInstaller:(id)sender { if (!self.updateInProgress) ShowAtomLensInstaller(); }
- (void)checkForUpdates:(id)sender {
    [self runWorkspaceCommand:@"window.atomLensCheckUpdates?.()"];
}
- (void)showPlugins:(id)sender { [self runWorkspaceCommand:@"window.atomLensShowPlugins?.()"]; }
- (void)showServers:(id)sender { [self runWorkspaceCommand:@"window.atomLensShowServers?.()"]; }
- (void)showGuide:(id)sender { [self runWorkspaceCommand:@"window.atomLensGuide?.()"]; }
- (void)captureWindow:(id)sender {
    if (!self.ready || self.window.attachedSheet) return;
    // Snapshot the composited web view (including WebGL) before presenting the save sheet.
    WKSnapshotConfiguration *configuration = [WKSnapshotConfiguration new];
    configuration.afterScreenUpdates = YES;
    [self.web takeSnapshotWithConfiguration:configuration completionHandler:^(NSImage *image, NSError *error) {
        NSBitmapImageRep *bitmap = image ? [NSBitmapImageRep imageRepWithData:image.TIFFRepresentation] : nil;
        NSData *data = [bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        if (!data) {
            [self showError:error.localizedDescription ?: AtomLensText(@"窗口截屏失败。", @"Could not capture the window.")];
            return;
        }
        NSSavePanel *panel = [NSSavePanel savePanel];
        panel.nameFieldStringValue = @"Atom Lens.png";
        panel.canCreateDirectories = YES;
        [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse response) {
            if (response != NSModalResponseOK) return;
            NSError *saveError = nil;
            if (![data writeToURL:panel.URL options:NSDataWritingAtomic error:&saveError]) [self showError:saveError.localizedDescription];
        }];
    }];
}
- (void)application:(NSApplication *)application openFiles:(NSArray<NSString *> *)filenames {
    [self deliverFiles:filenames]; [application replyToOpenOrPrint:NSApplicationDelegateReplySuccess];
}
- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    if (message.webView != self.web || !message.frameInfo.mainFrame || ![message.body isKindOfClass:NSDictionary.class] ||
        ![message.frameInfo.request.URL.host isEqualToString:@"127.0.0.1"] ||
        ![message.frameInfo.request.URL.port isEqual:self.baseURL.port]) return;
    NSString *action = message.body[@"action"]; id identifier = message.body[@"id"];
    if (![action isKindOfClass:NSString.class]) return;
    if ([action hasPrefix:@"structure"]) {
        [self structureRequest:message.body];
    } else if ([action isEqualToString:@"ready"]) {
        self.ready = YES;
        [self deliverFiles:self.pendingFiles]; self.pendingFiles = nil;
        [self schedulePresentationAfter:1.2];
    } else if ([action isEqualToString:@"viewerReady"] && !self.waitingForDocument) {
        [self presentWorkspace];
    } else if ([action isEqualToString:@"documentReady"]) {
        [self presentWorkspace];
    }
    else if ([action isEqualToString:@"titlebarSpace"]) {
        NSNumber *left = message.body[@"left"], *width = message.body[@"width"];
        if (![left isKindOfClass:NSNumber.class] || ![width isKindOfClass:NSNumber.class]) return;
        CGFloat height = [[self titlebarMetrics][@"height"] doubleValue];
        self.web.dragArea = NSMakeRect(left.doubleValue, 0, width.doubleValue, height);
    }
    else if ([action isEqualToString:@"readLanguage"]) {
        [self respond:identifier value:@{@"language":AtomLensText(@"zh-CN", @"en"),
                                        @"titlebar":[self titlebarMetrics],
                                        @"glassPlayback":@([AtomLensPlaybackPanel isAvailable])}];
    } else if ([action isEqualToString:@"showPlayback"]) {
        [self.playbackPopover close];
        self.playbackPopover = [AtomLensPlaybackPanel showForWebView:self.web settings:message.body];
        [self respond:identifier value:@{@"shown":@(self.playbackPopover != nil)}];
    } else if ([action isEqualToString:@"closePlayback"]) {
        [self.playbackPopover close];
        self.playbackPopover = nil;
    } else if ([action isEqualToString:@"setLanguage"]) {
        id language = message.body[@"language"];
        if ([@[@"en", @"zh-CN"] containsObject:language ?: NSNull.null]) {
            [NSUserDefaults.standardUserDefaults setObject:language forKey:AtomLensLanguageKey];
            [self createMenus];
            RefreshAtomLensInstallerLanguage();
        }
    }
    else if ([action isEqualToString:@"setAppearance"]) {
        id mode = message.body[@"mode"], dark = message.body[@"dark"];
        if (![@[@"light", @"dark", @"system"] containsObject:mode ?: NSNull.null] || ![dark isKindOfClass:NSNumber.class]) return;
        self.window.appearance = [mode isEqual:@"system"] ? nil : [NSAppearance appearanceNamed:[mode isEqual:@"dark"] ? NSAppearanceNameDarkAqua : NSAppearanceNameAqua];
        self.window.backgroundColor = [dark boolValue] ? [NSColor colorWithSRGBRed:21.0/255 green:21.0/255 blue:23.0/255 alpha:1.0] : NSColor.whiteColor;
    }
    else if ([action isEqualToString:@"openFiles"]) {
        [self openPanelAt:message.body[@"directory"] completion:^(NSArray *paths) { [self respond:identifier value:@{@"paths":paths}]; }];
    } else if ([action isEqualToString:@"chooseDirectory"]) {
        NSOpenPanel *panel = [NSOpenPanel openPanel]; panel.canChooseFiles = NO; panel.canChooseDirectories = YES;
        panel.canCreateDirectories = YES; panel.prompt = AtomLensText(@"保存到此目录", @"Save Here");
        [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse response) {
            [self respond:identifier value:@{@"path":response == NSModalResponseOK ? panel.URL.path : @""}];
        }];
    } else if ([action isEqualToString:@"saveAtomPaths"]) {
        NSString *text = message.body[@"text"];
        if (![text isKindOfClass:NSString.class] || text.length > 1048576 ||
            ![text hasPrefix:@"# Atom Lens | 3D paths in angstrom | frames "]) {
            [self respond:identifier value:@{@"error":AtomLensText(@"无效的路径数据", @"Invalid path data")}];
            return;
        }
        NSSavePanel *panel = [NSSavePanel savePanel];
        panel.nameFieldStringValue = @"Atom Lens Paths.obj";
        panel.canCreateDirectories = YES;
        [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse response) {
            if (response != NSModalResponseOK) {
                [self respond:identifier value:@{@"saved":@NO}];
                return;
            }
            if (![panel.URL.pathExtension.lowercaseString isEqualToString:@"obj"]) {
                [self respond:identifier value:@{@"error":AtomLensText(@"请使用 .obj 扩展名", @"Use the .obj extension")}];
                return;
            }
            NSError *error = nil;
            BOOL ok = [text writeToURL:panel.URL atomically:YES encoding:NSUTF8StringEncoding error:&error];
            [self respond:identifier value:ok ? @{@"saved":@YES} : @{@"error":error.localizedDescription ?: @"OBJ"}];
        }];
    } else if ([action isEqualToString:@"captureWindow"]) {
        [self captureWindow:nil];
    } else if ([action isEqualToString:@"installCodex"]) {
        [self showInstaller:nil]; [self respond:identifier value:@{}];
    } else if ([action isEqualToString:@"prepareUpdate"]) {
        if (AtomLensInstallationBusy()) {
            [self respond:identifier value:@{@"error":@"请等待 Codex 插件安装完成后再更新。"}];
        } else {
            self.updateInProgress = YES;
            [self respond:identifier value:@{}];
        }
    } else if ([action isEqualToString:@"cancelUpdate"]) {
        self.updateInProgress = NO;
        [self respond:identifier value:@{}];
    } else if ([action isEqualToString:@"restartForUpdate"] && self.updateInProgress) {
        self.updateInProgress = NO;
        [self respond:identifier value:@{}];
        [NSApp terminate:nil];
    }
}
- (void)webView:(WKWebView *)webView decidePolicyForNavigationAction:(WKNavigationAction *)action decisionHandler:(void (^)(WKNavigationActionPolicy))decisionHandler {
    NSURL *url = action.request.URL;
    BOOL allowed = [url.scheme isEqualToString:@"about"] ||
        ([url.host isEqualToString:@"127.0.0.1"] && [url.port isEqual:self.baseURL.port] && [url.path hasPrefix:self.baseURL.path]);
    decisionHandler(allowed ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
}
- (void)webView:(WKWebView *)webView runOpenPanelWithParameters:(WKOpenPanelParameters *)parameters initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(NSArray<NSURL *> *))completionHandler {
    NSOpenPanel *panel = [NSOpenPanel openPanel]; panel.allowsMultipleSelection = parameters.allowsMultipleSelection;
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse response) { completionHandler(response == NSModalResponseOK ? panel.URLs : nil); }];
}
- (void)webView:(WKWebView *)webView didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    if (error.code != NSURLErrorCancelled) [self showError:error.localizedDescription];
}
- (void)webView:(WKWebView *)webView didFailNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    if (error.code != NSURLErrorCancelled) [self showError:error.localizedDescription];
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)webView {
    [self releaseStructureSaves];
    [self showError:AtomLensText(@"查看窗口意外退出，请重新打开 Atom Lens。", @"The viewer closed unexpectedly. Reopen Atom Lens.")];
}
- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)sender {
    if (self.updateInProgress || AtomLensInstallationBusy()) { NSBeep(); return NSTerminateCancel; }
    return NSTerminateNow;
}
- (void)applicationWillTerminate:(NSNotification *)notification {
    if (self.tabShortcutMonitor) [NSEvent removeMonitor:self.tabShortcutMonitor];
    [self releaseStructureSaves];
    [self.input.fileHandleForWriting closeFile];
    // Closing stdin lets the host release local and SSH child processes.
    if (self.backend.running) {
        dispatch_semaphore_t finished = dispatch_semaphore_create(0);
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{ [self.backend waitUntilExit]; dispatch_semaphore_signal(finished); });
        if (dispatch_semaphore_wait(finished, dispatch_time(DISPATCH_TIME_NOW, 8 * NSEC_PER_SEC))) [self.backend terminate];
    }
}
- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender { return NO; }
@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        NSApplication *app = NSApplication.sharedApplication;
        AtomLensDesktop *delegate = [AtomLensDesktop new]; app.delegate = delegate; [app run];
    }
    return 0;
}
