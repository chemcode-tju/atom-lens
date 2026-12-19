#import <Foundation/Foundation.h>

// The URL is supplied only by a native save sheet, never by the web view.
@interface AtomLensStructureSaves : NSObject
+ (BOOL)validName:(NSString *)name byteCount:(NSNumber *)size;
- (NSDictionary *)begin:(NSURL *)target name:(NSString *)name byteCount:(NSNumber *)size;
- (NSDictionary *)process:(NSString *)action request:(NSDictionary *)request;
- (void)cancelAll;
@end
