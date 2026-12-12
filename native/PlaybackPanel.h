#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>

/// Native controls share the active viewer's playback state through the desktop bridge.
@interface AtomLensPlaybackPanel : NSViewController <NSPopoverDelegate>
+ (BOOL)isAvailable;
+ (NSPopover *)showForWebView:(WKWebView *)web settings:(NSDictionary *)settings;
@end
