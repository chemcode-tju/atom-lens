#import <Cocoa/Cocoa.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>


static NSString *const AtomLensBundleIdentifier = @"org.atom-lens.installer";

static NSImage *atomLensStatusIcon(void) {
    NSImage *image = [NSImage imageWithSize:NSMakeSize(18, 18) flipped:YES drawingHandler:^BOOL(NSRect rect) {
        CGContextRef ctx = NSGraphicsContext.currentContext.CGContext;
        if (!ctx) return NO;
        CGContextSaveGState(ctx);
        CGContextTranslateCTM(ctx, rect.origin.x, rect.origin.y);
        CGContextScaleCTM(ctx, rect.size.width / 18.0, rect.size.height / 18.0);
        CGContextSetAllowsAntialiasing(ctx, true);
        CGContextSetShouldAntialias(ctx, true);
        CGFloat cx = 8.85, cy = 9.0;
        CGFloat rx = 7.6, ry = 3.05;
        CGFloat strokeWidth = 1.1;
        CGFloat nucleusR = 1.55;
        CGFloat electronR = 1.22;
        [[NSColor blackColor] setStroke];
        [[NSColor blackColor] setFill];
        CGFloat orbitAngles[3] = {0.0, M_PI / 3.0, -M_PI / 3.0};
        for (int i = 0; i < 3; i++) {
            CGContextSaveGState(ctx);
            CGContextTranslateCTM(ctx, cx, cy);
            CGContextRotateCTM(ctx, orbitAngles[i]);
            CGContextSetLineWidth(ctx, strokeWidth);
            CGContextStrokeEllipseInRect(ctx, CGRectMake(-rx, -ry, rx * 2.0, ry * 2.0));
            CGContextRestoreGState(ctx);
        }
        CGContextFillEllipseInRect(ctx, CGRectMake(cx - nucleusR, cy - nucleusR, nucleusR * 2.0, nucleusR * 2.0));
        CGFloat dotAngles[3] = {0.0, -2.0 * M_PI / 3.0, 2.0 * M_PI / 3.0};
        for (int i = 0; i < 3; i++) {
            CGFloat dx = cx + rx * cos(dotAngles[i]);
            CGFloat dy = cy + rx * sin(dotAngles[i]);
            CGContextFillEllipseInRect(ctx, CGRectMake(dx - electronR, dy - electronR, electronR * 2.0, electronR * 2.0));
        }
        CGContextRestoreGState(ctx);
        return YES;
    }];
    image.template = YES;
    image.accessibilityDescription = @"Atom Lens 保存助手";
    return image;
}

@interface SnapshotSaver : NSObject <NSApplicationDelegate, NSMenuDelegate>
@property NSStatusItem *statusItem;
@property NSTask *connection;
@property BOOL stopping;
@property BOOL configuring;
@property BOOL reconnecting;
@property NSTextField *configField;
@property NSComboBox *hostField;
@property NSTextField *queueField;
@property NSMenuItem *openItem;
@property NSMenuItem *serversItem;
@property NSMenuItem *quitItem;
@property NSMenuItem *pairItem;
@property (copy) NSString *pairCode;
@property NSMenu *hostMenu;
@property (copy) NSArray<NSDictionary *> *hosts;

@end

@implementation SnapshotSaver
- (NSURL *)pythonURL {
    NSString *path = [NSBundle.mainBundle pathForResource:@"python-executable" ofType:@"txt"];
    NSString *python = path ? [NSString stringWithContentsOfFile:path encoding:NSUTF8StringEncoding error:nil] : nil;
    python = [python stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
    return [NSURL fileURLWithPath:python.length ? python : @"/usr/bin/python3"];
}
- (NSURL *)atomLensURL {
    // Prefer the app that supplied this helper's runtime when several copies are installed.
    NSString *runtime = self.pythonURL.path;
    NSRange resources = [runtime rangeOfString:@".app/Contents/Resources/" options:NSBackwardsSearch];
    if (resources.location != NSNotFound) {
        NSURL *app = [NSURL fileURLWithPath:[runtime substringToIndex:resources.location + @".app".length]];
        if ([[NSBundle bundleWithURL:app].bundleIdentifier isEqualToString:AtomLensBundleIdentifier]) return app;
    }
    return [NSWorkspace.sharedWorkspace URLForApplicationWithBundleIdentifier:AtomLensBundleIdentifier];
}
- (void)copyPairCode:(id)sender {
    if (self.pairCode.length != 32) { NSBeep(); return; }
    NSPasteboard *board = NSPasteboard.generalPasteboard;
    [board prepareForNewContentsWithOptions:NSPasteboardContentsCurrentHostOnly];
    [board setString:self.pairCode forType:NSPasteboardTypeString];
    [board setString:@"" forType:@"org.nspasteboard.ConcealedType"];
    NSInteger revision = board.changeCount;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 90 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        if (board.changeCount == revision) [board clearContents];
    });
}
- (void)openAtomLens:(id)sender {
    NSURL *app = [self atomLensURL];
    if (!app) return;
    [NSWorkspace.sharedWorkspace openApplicationAtURL:app configuration:[NSWorkspaceOpenConfiguration configuration]
        completionHandler:^(NSRunningApplication *application, NSError *error) {
            if (!error) return;
            dispatch_async(dispatch_get_main_queue(), ^{ [self showError:error.localizedDescription title:@"无法打开 Atom Lens"]; });
        }];
}
- (NSMenuItem *)itemWithTitle:(NSString *)title action:(SEL)action {
    NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:title action:action keyEquivalent:@""];
    item.target = self;
    return item;
}
- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
    self.statusItem = [NSStatusBar.systemStatusBar statusItemWithLength:NSSquareStatusItemLength];
    self.statusItem.button.image = atomLensStatusIcon();
    self.statusItem.button.imagePosition = NSImageOnly;
    self.statusItem.button.accessibilityLabel = @"Atom Lens 保存助手";

    NSMenu *menu = [NSMenu new];
    menu.autoenablesItems = NO;
    menu.delegate = self;
    self.openItem = [self itemWithTitle:@"打开 Atom Lens" action:@selector(openAtomLens:)];
    self.serversItem = [[NSMenuItem alloc] initWithTitle:@"远程保存" action:nil keyEquivalent:@""];
    self.hostMenu = [NSMenu new];
    self.hostMenu.autoenablesItems = NO;
    self.serversItem.submenu = self.hostMenu;
    self.quitItem = [self itemWithTitle:@"退出保存助手" action:@selector(quitHelper:)];
    [menu addItem:self.openItem];
    [menu addItem:[NSMenuItem separatorItem]];
    self.pairItem = [self itemWithTitle:@"复制本机配对码" action:@selector(copyPairCode:)];
    self.pairItem.toolTip = @"将配对码粘贴到当前 Mac 的 Atom Lens 保存窗口。";
    [menu addItem:self.pairItem];
    [menu addItem:self.serversItem];
    [menu addItem:[NSMenuItem separatorItem]];
    [menu addItem:self.quitItem];
    self.statusItem.menu = menu;
    [self menuNeedsUpdate:menu];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{ [self watch]; });
}
- (void)menuNeedsUpdate:(NSMenu *)menu {
    self.openItem.enabled = [self atomLensURL] != nil;
    self.openItem.toolTip = self.openItem.enabled ? nil : @"请先安装 Atom Lens。";
    self.quitItem.enabled = !self.configuring;
    self.pairItem.enabled = self.pairCode.length == 32;
    [self.hostMenu removeAllItems];
    NSUInteger connected = 0;
    for (NSDictionary *profile in self.hosts) {
        BOOL ready = [profile[@"ready"] boolValue];
        if (ready) connected++;
        NSString *status = ready ? @"已连接" : [profile[@"missing"] boolValue] ? @"请安装或更新服务器插件" : @"未连接";
        NSString *title = [NSString stringWithFormat:@"%@ · %@", profile[@"host"], status];
        NSMenuItem *item = [self itemWithTitle:title action:@selector(configure:)];
        item.toolTip = [profile[@"automatic"] boolValue] ? @"Codex 自动识别 · 点击可设置独立连接" : @"点击可管理独立连接";
        item.representedObject = profile;
        item.enabled = !self.configuring;
        [self.hostMenu addItem:item];
    }
    NSString *summary;
    if (connected) summary = [NSString stringWithFormat:@"%lu 台已连接", (unsigned long)connected];
    else if (self.hosts.count) summary = @"未连接";
    else if (self.hosts) summary = @"等待远程连接";
    else summary = self.reconnecting ? @"正在重新连接…" : @"正在连接…";
    self.serversItem.title = [@"远程保存 · " stringByAppendingString:summary];
    if (self.hostMenu.numberOfItems) [self.hostMenu addItem:[NSMenuItem separatorItem]];
    NSMenuItem *settings = [self itemWithTitle:self.configuring ? @"正在更新连接…" : @"添加独立连接…"
        action:@selector(configure:)];
    settings.enabled = !self.configuring;
    [self.hostMenu addItem:settings];
}
- (id)runSetup:(NSDictionary *)request error:(NSString **)message {
    NSTask *task = [NSTask new]; NSPipe *output = [NSPipe pipe], *input = [NSPipe pipe];
    task.executableURL = [self pythonURL];
    task.arguments = @[@"-E", @"-s", @"-B", [NSBundle.mainBundle pathForResource:@"connection" ofType:@"py"]];
    task.standardInput = input; task.standardOutput = output; task.standardError = output;
    NSError *error = nil;
    if (![task launchAndReturnError:&error]) { *message = error.localizedDescription; return nil; }
    [input.fileHandleForWriting writeData:[NSJSONSerialization dataWithJSONObject:request options:0 error:nil]];
    [input.fileHandleForWriting closeFile];
    NSData *data = [output.fileHandleForReading readDataToEndOfFile];
    [task waitUntilExit];
    id result = task.terminationStatus == 0 ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    if (!result) *message = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding] ?: @"SSH 配置失败";
    return result;
}
- (void)refreshHosts {
    NSString *error;
    NSArray *hosts = [self runSetup:@{@"action":@"aliases", @"config":self.configField.stringValue} error:&error];
    NSString *selected = self.hostField.stringValue;
    [self.hostField removeAllItems];
    if (hosts) [self.hostField addItemsWithObjectValues:hosts];
    self.hostField.stringValue = selected;
    self.hostField.toolTip = hosts ? nil : error;
}
- (void)browseConfig:(id)sender {
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.showsHiddenFiles = YES; panel.canChooseDirectories = NO;
    panel.directoryURL = [NSURL fileURLWithPath:[self.configField.stringValue.stringByExpandingTildeInPath stringByDeletingLastPathComponent]];
    if ([panel runModal] == NSModalResponseOK) {
        self.configField.stringValue = panel.URL.path;
        [self refreshHosts];
    }
}
- (void)showError:(NSString *)message title:(NSString *)title {
    NSAlert *alert = [NSAlert new]; alert.messageText = title;
    alert.informativeText = message; [NSApp activateIgnoringOtherApps:YES]; [alert runModal];
}
- (void)applyConfiguration:(NSDictionary *)request {
    self.configuring = YES;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0), ^{
        NSString *error = nil;
        id result = [self runSetup:request error:&error];
        dispatch_async(dispatch_get_main_queue(), ^{
            self.configuring = NO;
            if (!result) [self showError:error title:@"SSH 连接设置失败"];
        });
    });
}
- (void)configure:(id)sender {
    if (self.configuring) return;
    NSDictionary *old = [sender representedObject];
    NSAlert *alert = [NSAlert new]; alert.messageText = @"独立 SSH 连接设置";
    alert.informativeText = @"Codex 活跃的远程主机会自动识别。需要固定连接或自定义队列路径时，在这里单独配置该服务器。";
    [alert addButtonWithTitle:@"安装脚本并连接"]; [alert addButtonWithTitle:@"取消"];
    BOOL custom = old && ![old[@"automatic"] boolValue];
    if (custom) [alert addButtonWithTitle:@"移除独立配置"];
    NSView *form = [[NSView alloc] initWithFrame:NSMakeRect(0,0,400,104)];
    self.configField = [NSTextField textFieldWithString:old[@"config"] ?: @"~/.ssh/config"];
    self.hostField = [[NSComboBox alloc] initWithFrame:NSMakeRect(85,38,305,24)];
    self.hostField.stringValue = old[@"host"] ?: @"";
    self.queueField = [NSTextField textFieldWithString:old[@"queue"] ?: @"~/.local/share/structure-viewer/snapshot-queue.pyz"];
    self.configField.frame = NSMakeRect(85,72,240,24);
    self.configField.target = self; self.configField.action = @selector(configEntered:);
    self.queueField.frame = NSMakeRect(85,4,305,24);
    NSArray *fields = @[self.configField,self.hostField,self.queueField];
    NSArray *labels = @[@"SSH 配置", @"主机别名", @"远程脚本"];
    for (NSUInteger i=0;i<fields.count;i++) {
        NSControl *field=fields[i]; NSTextField *label=[NSTextField labelWithString:labels[i]];
        label.frame=NSMakeRect(0,field.frame.origin.y+3,82,20); field.accessibilityLabel=labels[i];
        [form addSubview:label]; [form addSubview:field];
    }
    NSButton *browse=[NSButton buttonWithTitle:@"选择…" target:self action:@selector(browseConfig:)];
    browse.frame=NSMakeRect(329,70,68,28); [form addSubview:browse];
    if (old) {self.configField.editable=NO; self.hostField.enabled=NO; browse.enabled=NO;}
    [self refreshHosts]; alert.accessoryView=form;
    [NSApp activateIgnoringOtherApps:YES];
    NSModalResponse choice=[alert runModal];
    if (custom && choice==NSAlertThirdButtonReturn) {
        [self applyConfiguration:@{@"action":@"remove",@"config":old[@"config"],@"host":old[@"host"]}];
        return;
    }
    if (choice != NSAlertFirstButtonReturn) return;
    NSDictionary *request=@{@"action":@"install",@"config":self.configField.stringValue,@"host":self.hostField.stringValue,@"queue":self.queueField.stringValue};
    [self applyConfiguration:request];
}
- (void)configEntered:(id)sender { [self refreshHosts]; }
- (void)quitHelper:(id)sender { [NSApp terminate:sender]; }
- (void)applicationWillTerminate:(NSNotification *)notification {
    self.stopping = YES;
    if (self.connection.running) [self.connection terminate];
}
- (NSString *)save:(NSData *)data name:(NSString *)name language:(NSString *)language host:(NSString *)host {
    BOOL english = [language isEqualToString:@"en"];
    [NSApp activateIgnoringOtherApps:YES];
    NSSavePanel *panel = [NSSavePanel savePanel];
    panel.title = english ? @"Save structure image or animation" : @"保存结构图像或动画";
    panel.prompt = english ? @"Save" : @"保存";
    panel.message = [NSString stringWithFormat:english ? @"Atom Lens export from %@. Save only if you requested it." : @"来自 %@ 的 Atom Lens 导出。请仅保存你发起的文件。", host];
    panel.nameFieldLabel = english ? @"Save As:" : @"存储为："; panel.nameFieldStringValue = name;
    panel.allowedContentTypes = @[[UTType typeWithFilenameExtension:name.pathExtension]];
    panel.canCreateDirectories = YES;
    panel.directoryURL = [[NSFileManager defaultManager] URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask].firstObject;
    if ([panel runModal] != NSModalResponseOK) return @"cancelled";
    if (!panel.URL.isFileURL || [panel.URL.pathExtension caseInsensitiveCompare:name.pathExtension] != NSOrderedSame) return @"error";
    NSError *error = nil;
    if (![data writeToURL:panel.URL options:NSDataWritingAtomic error:&error]) {
        NSAlert *alert = [NSAlert new]; alert.messageText = english ? @"Save failed" : @"保存失败"; alert.informativeText = error.localizedDescription;
        [alert runModal]; return @"error";
    }
    return @"saved";
}
- (NSString *)receive:(NSDictionary *)snapshot {
    NSString *name = snapshot[@"name"], *encoded = snapshot[@"data"];
    NSArray *route = snapshot[@"route"];
    if (![name isKindOfClass:NSString.class] || ![encoded isKindOfClass:NSString.class] ||
        ![route isKindOfClass:NSArray.class] || route.count != 2 || ![route[1] isKindOfClass:NSString.class] ||
        ![snapshot[@"language"] isKindOfClass:NSString.class] ||
        ![[NSPredicate predicateWithFormat:@"SELF MATCHES %@", @"(?!\\.)[\\p{L}\\p{N}_ .()\\-]{1,100}\\.(png|jpeg|pdf|gif|mov|mp4)"] evaluateWithObject:name]) return @"error";
    NSData *image = [[NSData alloc] initWithBase64EncodedString:encoded options:0];
    NSDictionary *signatures = @{@"png": @[@137,@80,@78,@71,@13,@10,@26,@10], @"jpeg": @[@255,@216,@255], @"pdf": @[@37,@80,@68,@70,@45], @"gif": @[@71,@73,@70,@56]};
    NSArray *signature = [name isKindOfClass:NSString.class] ? signatures[name.pathExtension] : nil;
    BOOL movie = [@[@"mp4",@"mov"] containsObject:name.pathExtension];
    BOOL valid = image.length && (signature || movie) &&
                 [name isEqualToString:name.lastPathComponent] && image.length >= signature.count;
    for (NSUInteger i = 0; valid && i < signature.count; i++) valid = ((const unsigned char *)image.bytes)[i] == [signature[i] unsignedCharValue];
    if (movie) valid = valid && image.length >= 12 && memcmp(((const char *)image.bytes)+4, "ftyp", 4) == 0;
    if (!valid) return @"error";
    __block NSString *result;
    dispatch_sync(dispatch_get_main_queue(), ^{ result = [self save:image name:name language:snapshot[@"language"] host:route[1]]; });
    return result;
}
- (void)watch {
    while (!self.stopping) {
        @autoreleasepool {
            NSTask *task = [NSTask new]; NSPipe *output = [NSPipe pipe]; NSPipe *input = [NSPipe pipe];
            self.connection = task;
            task.executableURL = [self pythonURL];
            task.arguments = @[@"-E", @"-s", @"-B", @"-u", [NSBundle.mainBundle pathForResource:@"broker" ofType:@"py"]];
            task.standardOutput = output; task.standardInput = input;
            task.standardError = [NSFileHandle fileHandleWithNullDevice];
            if ([task launchAndReturnError:nil]) {
                if (self.stopping) [task terminate];
                NSMutableData *buffer = [NSMutableData new];
                @try {
                    while (!self.stopping) {
                        NSData *block = [output.fileHandleForReading availableData];
                        if (!block.length) break;
                        [buffer appendData:block];
                        while (YES) {
                            NSRange newline = [buffer rangeOfData:[NSData dataWithBytes:"\n" length:1] options:0 range:NSMakeRange(0,buffer.length)];
                            if (newline.location == NSNotFound) break;
                            NSData *line = [buffer subdataWithRange:NSMakeRange(0,newline.location)];
                            [buffer replaceBytesInRange:NSMakeRange(0,newline.location+1) withBytes:NULL length:0];
                            NSDictionary *message = [NSJSONSerialization JSONObjectWithData:line options:0 error:nil];
                            if (![message isKindOfClass:NSDictionary.class]) continue;
                            if ([message[@"kind"] isEqual:@"identity"]) {
                                dispatch_async(dispatch_get_main_queue(), ^{
                                    self.pairCode = message[@"code"];
                                    self.pairItem.title = [NSString stringWithFormat:@"复制本机配对码 · %@ · %@", message[@"model"], message[@"tag"]];
                                });
                                continue;
                            }
                            if ([message[@"kind"] isEqual:@"hosts"]) {
                                dispatch_async(dispatch_get_main_queue(), ^{ self.hosts = message[@"hosts"]; });
                                continue;
                            }
                            NSString *identifier = message[@"id"];
                            if (![message[@"kind"] isEqual:@"snapshot"] || ![identifier isKindOfClass:NSString.class] || ![[NSUUID alloc] initWithUUIDString:identifier]) continue;
                            NSString *status = [self receive:message];
                            NSData *reply = [NSJSONSerialization dataWithJSONObject:@{@"id":identifier, @"route":message[@"route"], @"status":status,
                                @"receiver":message[@"receiver"], @"session":message[@"session"]} options:0 error:nil];
                            [input.fileHandleForWriting writeData:reply];
                            [input.fileHandleForWriting writeData:[NSData dataWithBytes:"\n" length:1]];
                        }
                    }
                } @catch (NSException *exception) { /* SSH was interrupted; reconnect below. */ }
                [input.fileHandleForWriting closeFile];
                if (task.running) [task terminate];
                [task waitUntilExit];
            }
            self.connection = nil;
            dispatch_async(dispatch_get_main_queue(), ^{
                self.hosts = nil;
                self.pairCode = nil;
                self.reconnecting = YES;
            });
            if (!self.stopping) [NSThread sleepForTimeInterval:5];
        }
    }
}
@end

int main(void) {
    @autoreleasepool {
        NSApplication *application = [NSApplication sharedApplication];
        SnapshotSaver *delegate = [SnapshotSaver new]; application.delegate = delegate;
        [application run];
    }
    return 0;
}
