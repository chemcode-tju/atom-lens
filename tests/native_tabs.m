// Build with clang -fobjc-arc tests/native_tabs.m native/PlaybackPanel.m
// native/StructureSave.m -framework Cocoa -framework WebKit. No application
// bundle, background server, real windows or persisted web data are needed.
#import <assert.h>
#define main atom_lens_desktop_main
#include "../native/Desktop.m"
#undef main

void ShowAtomLensInstaller(void) {}
void RefreshAtomLensInstallerLanguage(void) {}
BOOL AtomLensInstallationBusy(void) { return NO; }
static int closeCount;

// Route synthetic events only to the hidden test window. No app activation.
@interface TestApplication : NSApplication
@property NSWindow *testWindow;
@end
@implementation TestApplication
- (NSWindow *)keyWindow { return self.testWindow; }
- (NSWindow *)mainWindow { return self.testWindow; }
@end

@interface TestWindow : NSWindow
@end
@implementation TestWindow
- (void)performClose:(id)sender { closeCount++; }
@end

static NSEvent *Key(NSString *key, NSEventModifierFlags flags, BOOL repeat) {
    return [NSEvent keyEventWithType:NSEventTypeKeyDown location:NSZeroPoint modifierFlags:flags
        timestamp:0 windowNumber:NSApp.keyWindow.windowNumber context:nil characters:key
        charactersIgnoringModifiers:key isARepeat:repeat keyCode:0];
}

static void Pump(void) {
    [NSRunLoop.currentRunLoop runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.02]];
}

static id JS(WKWebView *view, NSString *script) {
    __block BOOL complete = NO;
    __block id value = nil;
    [view evaluateJavaScript:script completionHandler:^(id result, NSError *error) {
        if (error) { NSLog(@"%@", error); exit(2); }
        complete = YES;
        value = result;
    }];
    NSDate *end = [NSDate dateWithTimeIntervalSinceNow:7];
    while (!complete && end.timeIntervalSinceNow > 0) Pump();
    assert(complete);
    return value;
}

int main(void) {
    @autoreleasepool {
        TestApplication *app = TestApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyProhibited];
        AtomLensDesktop *desktop = [AtomLensDesktop new];
        desktop.window = [[TestWindow alloc] initWithContentRect:NSMakeRect(0,0,630,500)
            styleMask:NSWindowStyleMaskBorderless backing:NSBackingStoreBuffered defer:YES];
        app.testWindow = desktop.window;
        [desktop installTabShortcuts];
        [desktop prepareWorkspace];
        // No URL is configured. The web view should already own keyboard
        // focus when it loads a toolbar, before AppKit can select Search.
        assert(desktop.window.firstResponder == desktop.web);
        desktop.presented = YES;
        desktop.ready = YES;
        [desktop createMenus];
        NSMutableDictionary *menu = [NSMutableDictionary dictionary];
        for (NSMenuItem *section in NSApp.mainMenu.itemArray)
            for (NSMenuItem *item in section.submenu.itemArray)
                if (item.action == @selector(performTabMenu:)) menu[item.representedObject] = item;
        assert(menu.count == 8);
        [desktop.web loadHTMLString:
            @"<body><button id=search>Search</button><dialog id=d>test</dialog><iframe srcdoc='<dialog id=sub>test</dialog>'></iframe>"
             "<script>var calls=[];window.atomLensTabAction=action=>{calls.push(action);return true;}</script>"
            baseURL:nil];
        NSDate *end = [NSDate dateWithTimeIntervalSinceNow:15];
        while (desktop.web.loading && end.timeIntervalSinceNow > 0) Pump();
        assert([JS(desktop.web,@"typeof atomLensTabAction") isEqual:@"function"]);
        assert([JS(desktop.web,@"document.activeElement === document.body") boolValue]);
        assert(desktop.canUseTabActions);
        NSEventModifierFlags cmd = NSEventModifierFlagCommand, shift = NSEventModifierFlagShift, ctrl = NSEventModifierFlagControl;
        NSArray *samples = @[
            @[@"t", @(cmd), @"new"], @[@"w", @(cmd), @"close"],
            @[@"A", @(cmd|shift), @"search"], @[@"T", @(cmd|shift), @"reopen"], @[@"L", @(cmd|shift), @"fold"],
            @[@"\t", @(ctrl), @"next"], @[@"\x19", @(ctrl|shift), @"previous"],
            @[@"\t", @(ctrl|shift), @"previous"]
        ];
        for (NSArray *sample in samples) {
            NSEvent *event = Key(sample[0], [sample[1] unsignedIntegerValue], NO);
            assert([AtomLensTabShortcut(event) isEqual:sample[2]]);
            [NSApp sendEvent:event];
        }
        for (int digit = 1; digit <= 9; digit++)
            [NSApp sendEvent:Key([NSString stringWithFormat:@"%d", digit],cmd,NO)];
        [desktop performTabMenu:menu[@"vertical"]];
        [NSApp sendEvent:Key(@"w",cmd,YES)];
        assert(AtomLensTabShortcut(Key(@"t",cmd|NSEventModifierFlagOption,NO)) == nil);
        assert(AtomLensTabShortcut(Key(@"a",cmd,NO)) == nil);
        assert(AtomLensTabShortcut(Key(@"0",cmd,NO)) == nil);
        assert(AtomLensTabShortcut(Key(@"\t",shift,NO)) == nil);
        NSString *calls = JS(desktop.web,@"calls.join(',')");
        assert([calls isEqual:@"new,close,search,reopen,fold,next,previous,previous,1,2,3,4,5,6,7,8,9,vertical"]);
        app.testWindow = nil;
        assert(!desktop.canUseTabActions);
        assert(![desktop validateMenuItem:menu[@"search"]]);
        app.testWindow = desktop.window;
        JS(desktop.web,@"d.showModal()");
        [NSApp sendEvent:Key(@"w",cmd,NO)];
        JS(desktop.web,@"d.close();document.querySelector('iframe').contentDocument.querySelector('dialog').showModal()");
        [NSApp sendEvent:Key(@"t",cmd,NO)];
        assert([JS(desktop.web,@"calls.join(',')") isEqual:calls]);
        JS(desktop.web,@"document.querySelector('iframe').style.display='none';delete window.atomLensTabAction");
        [desktop dispatchTabAction:@"close"];
        JS(desktop.web,@"window.atomLensTabAction=()=>{throw Error('simulated failure')};void 0");
        [desktop dispatchTabAction:@"close"];
        JS(desktop.web,@"window.atomLensTabAction=async ()=>false;void 0");
        [desktop dispatchTabAction:@"new"];
        JS(desktop.web,@"true");
        assert(closeCount == 0);
        [desktop dispatchTabAction:@"close"];
        end = [NSDate dateWithTimeIntervalSinceNow:4];
        while (!closeCount && end.timeIntervalSinceNow > 0) Pump();
        assert(closeCount == 1);
        desktop.updateInProgress = YES;
        [desktop dispatchTabAction:@"close"];
        JS(desktop.web,@"true");
        assert(closeCount == 1);
        [NSEvent removeMonitor:desktop.tabShortcutMonitor];
        NSLog(@"PASS native Cocoa menu and WKWebView tab actions, modal guards, repeat and close fallback.");
    }
    return 0;
}
