#import <Cocoa/Cocoa.h>
#include <errno.h>
#include <sys/event.h>
#include <unistd.h>

static BOOL WaitForExit(pid_t pid) {
    int queue = kqueue();
    if (queue == -1) return NO;
    struct kevent change, result;
    EV_SET(&change, pid, EVFILT_PROC, EV_ADD | EV_ONESHOT, NOTE_EXIT, 0, NULL);
    struct timespec timeout = {45, 0};
    int received = kevent(queue, &change, 1, &result, 1, &timeout);
    BOOL exited = (received == -1 && errno == ESRCH) ||
        (received == 1 && ((result.flags & EV_ERROR) ? result.data == ESRCH : (result.fflags & NOTE_EXIT) != 0));
    close(queue);
    return exited;
}

static BOOL Relaunch(NSString *app) {
    NSTask *task = [NSTask new];
    task.executableURL = [NSURL fileURLWithPath:@"/usr/bin/open"];
    task.arguments = @[@"-n", app];
    if (![task launchAndReturnError:nil]) return NO;
    [task waitUntilExit];
    return task.terminationStatus == 0;
}

static void ShowFailure(NSString *backup) {
    [NSApplication.sharedApplication setActivationPolicy:NSApplicationActivationPolicyAccessory];
    [NSApp activateIgnoringOtherApps:YES];
    NSAlert *alert = [NSAlert new];
    alert.messageText = @"Atom Lens • Update failed";
    alert.informativeText = backup
        ? [NSString stringWithFormat:@"The previous app is available at:\n%@", backup]
        : @"Open Atom Lens and try the update again.";
    [alert runModal];
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 4) return 1;
        pid_t parent = atoi(argv[1]);
        NSString *app = [NSFileManager.defaultManager stringWithFileSystemRepresentation:argv[2] length:strlen(argv[2])];
        NSString *candidate = [NSFileManager.defaultManager stringWithFileSystemRepresentation:argv[3] length:strlen(argv[3])];
        NSString *work = candidate.stringByDeletingLastPathComponent;
        if (parent <= 1 || ![work.lastPathComponent hasPrefix:@"atomlens-update-"] ||
            ![work.stringByDeletingLastPathComponent isEqualToString:app.stringByDeletingLastPathComponent] ||
            ![candidate.lastPathComponent isEqualToString:app.lastPathComponent]) return 1;
        if (!WaitForExit(parent)) {
            [NSFileManager.defaultManager removeItemAtPath:work error:nil];
            ShowFailure(nil);
            return 1;
        }
        const char *destination = app.fileSystemRepresentation;
        const char *staged = candidate.fileSystemRepresentation;
        BOOL swapped = renamex_np(staged, destination, RENAME_SWAP) == 0;
        BOOL success = swapped && Relaunch(app);
        if (!success && swapped && renamex_np(staged, destination, RENAME_SWAP) != 0) {
            ShowFailure(candidate);
            return 1;
        }
        [NSFileManager.defaultManager removeItemAtPath:work error:nil];
        if (!success) {
            Relaunch(app);
            ShowFailure(nil);
        }
        return success ? 0 : 1;
    }
}
