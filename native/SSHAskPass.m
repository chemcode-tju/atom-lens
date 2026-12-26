// OpenSSH starts this short-lived helper only for a user-initiated login.
// Answers go directly to its pipe, never through the viewer or a settings file.
#import <Cocoa/Cocoa.h>
#include <unistd.h>

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 2 || isatty(STDOUT_FILENO)) return 1;
        NSString *prompt = [NSString stringWithUTF8String:argv[1]];
        if (!prompt.length || prompt.length > 8192) return 1;
        NSApplication *app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        [app activateIgnoringOtherApps:YES];
        NSString *kind = NSProcessInfo.processInfo.environment[@"SSH_ASKPASS_PROMPT"];
        BOOL confirm = [kind isEqualToString:@"confirm"] || [prompt containsString:@"(yes/no"];
        BOOL info = [kind isEqualToString:@"none"];
        BOOL zh = [NSLocale.preferredLanguages.firstObject hasPrefix:@"zh"];
        NSAlert *alert = [NSAlert new];
        alert.messageText = confirm ? (zh ? @"Atom Lens · 核对 SSH 主机指纹" : @"Atom Lens · Verify SSH host key")
                                    : (zh ? @"Atom Lens · SSH 认证" : @"Atom Lens · SSH authentication");
        alert.informativeText = prompt;
        NSSecureTextField *answer = nil;
        if (!confirm && !info) {
            answer = [[NSSecureTextField alloc] initWithFrame:NSMakeRect(0, 0, 360, 26)];
            alert.accessoryView = answer;
            alert.window.initialFirstResponder = answer;
        }
        if (confirm) {
            [alert addButtonWithTitle:zh ? @"取消" : @"Cancel"];
            [alert addButtonWithTitle:zh ? @"信任并连接" : @"Trust and connect"];
        } else {
            [alert addButtonWithTitle:zh ? @"继续" : @"Continue"];
            if (!info) [alert addButtonWithTitle:zh ? @"取消" : @"Cancel"];
        }
        NSModalResponse response = [alert runModal];
        if (info) return 0;
        if (confirm) {
            if (response != NSAlertSecondButtonReturn) return 1;
            puts("yes");
        } else {
            if (response != NSAlertFirstButtonReturn) return 1;
            puts(answer.stringValue.UTF8String);
            answer.stringValue = @"";
        }
    }
    return 0;
}
