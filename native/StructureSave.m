#import "StructureSave.h"
#import <fcntl.h>
#import <stdio.h>
#import <unistd.h>

extern NSString *AtomLensText(NSString *zh, NSString *en);

static NSDictionary *SaveError(NSString *reason) {
    return @{@"error":reason};
}

static NSDictionary *InvalidTransfer(void) {
    return SaveError(AtomLensText(@"无效的导出分块", @"Invalid export chunk."));
}

static NSDictionary *FileExists(void) {
    return SaveError(AtomLensText(@"该文件已存在。请选择新的文件名。", @"This file already exists. Choose a new name."));
}

static BOOL ValidNumber(NSNumber *number) {
    return [number isKindOfClass:NSNumber.class] && CFGetTypeID((__bridge CFTypeRef)number) != CFBooleanGetTypeID()
        && number.doubleValue >= 0 && number.doubleValue <= 9007199254740991.0 && number.doubleValue == number.longLongValue;
}

@interface AtomLensStructureSave : NSObject
@property NSURL *target;
@property NSURL *temporary;
@property NSFileHandle *output;
@property long long expected;
@property long long offset;
@end

@implementation AtomLensStructureSave
- (void)dealloc {
    [_output closeAndReturnError:nil];
    if (_temporary) [NSFileManager.defaultManager removeItemAtURL:_temporary error:nil];
}
@end

@implementation AtomLensStructureSaves {
    NSMutableDictionary<NSString *, AtomLensStructureSave *> *_saves;
}

+ (BOOL)validName:(NSString *)name byteCount:(NSNumber *)size {
    if (![name isKindOfClass:NSString.class] || !name.length || name.length > 255 ||
        !ValidNumber(size) || !size.longLongValue || [name hasPrefix:@"."] || [name hasPrefix:@" "] ||
        [name hasSuffix:@" "] || [name hasSuffix:@"."] ||
        [name rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound ||
        [name rangeOfCharacterFromSet:[NSCharacterSet characterSetWithCharactersInString:@"<>:\"/\\|?*"]].location != NSNotFound)
        return NO;
    NSString *pattern = @"(?i)^(?:POSCAR|CONTCAR|XDATCAR|CHG|CHGCAR|CHGDIFF|AECCAR[012]|PARCHG|LOCPOT|ELFCAR|dump|data)(?:[_ -][A-Za-z0-9_+-]+)*$"
                         "|\\.(?:(?:ext)?xyz|dump|lammpstrj)(?:\\.gz)?$"
                         "|\\.(?:vasp|traj|gro|data|lmp|lammps|trr|xtc|pdb|cif|mmcif|chg|chgcar|chgdiff|parchg|locpot|elfcar|txt|lens\\.json)$";
    return [name rangeOfString:pattern options:NSRegularExpressionSearch].location != NSNotFound;
}

- (NSDictionary *)begin:(NSURL *)target name:(NSString *)name byteCount:(NSNumber *)size {
    if (![AtomLensStructureSaves validName:name byteCount:size] || !target.isFileURL ||
        ![AtomLensStructureSaves validName:target.lastPathComponent byteCount:size] ||
        ![target.pathExtension.lowercaseString isEqualToString:name.pathExtension.lowercaseString])
        return SaveError(AtomLensText(@"请保留原来的文件扩展名。", @"Keep the suggested filename extension."));
    if ([NSFileManager.defaultManager fileExistsAtPath:target.path]) return FileExists();
    NSString *temporaryName = [NSString stringWithFormat:@".atom-lens-%@.partial", NSUUID.UUID.UUIDString];
    NSURL *temporary = [target.URLByDeletingLastPathComponent URLByAppendingPathComponent:temporaryName];
    int fd = open(temporary.fileSystemRepresentation, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0) return SaveError([NSError errorWithDomain:NSPOSIXErrorDomain code:errno userInfo:nil].localizedDescription);
    AtomLensStructureSave *save = [AtomLensStructureSave new];
    save.temporary = temporary;
    save.target = target;
    save.expected = size.longLongValue;
    save.output = [[NSFileHandle alloc] initWithFileDescriptor:fd closeOnDealloc:YES];
    if (!_saves) _saves = [NSMutableDictionary new];
    NSString *handle = NSUUID.UUID.UUIDString;
    _saves[handle] = save;
    return @{@"handle":handle};
}

- (NSDictionary *)process:(NSString *)action request:(NSDictionary *)request {
    NSString *handle = request[@"handle"];
    if (![handle isKindOfClass:NSString.class]) return InvalidTransfer();
    AtomLensStructureSave *save = _saves[handle];
    if ([action isEqualToString:@"structureCancel"]) {
        [_saves removeObjectForKey:handle];
        return @{@"cancelled":@YES};
    }
    if (!save) return InvalidTransfer();
    NSError *error = nil;
    if ([action isEqualToString:@"structureAppend"]) {
        NSString *data = request[@"data"];
        NSNumber *offset = request[@"offset"];
        if (![data isKindOfClass:NSString.class] || !data.length || data.length > 1048576 ||
            !ValidNumber(offset) || offset.longLongValue != save.offset) return InvalidTransfer();
        NSData *decoded = [[NSData alloc] initWithBase64EncodedString:data options:0];
        if (!decoded.length || decoded.length > save.expected - save.offset) return InvalidTransfer();
        if (![save.output writeData:decoded error:&error]) {
            [_saves removeObjectForKey:handle];
            return SaveError(error.localizedDescription);
        }
        save.offset += decoded.length;
        return @{@"next":@(save.offset)};
    }
    if (![action isEqualToString:@"structureFinish"] || save.offset != save.expected) return InvalidTransfer();
    [_saves removeObjectForKey:handle];
    if (![save.output closeAndReturnError:&error]) return SaveError(error.localizedDescription);
    save.output = nil;
    // Publish in one step, without an overwrite race if another app created the target.
    if (renamex_np(save.temporary.fileSystemRepresentation, save.target.fileSystemRepresentation, RENAME_EXCL)) {
        int code = errno;
        return code == EEXIST ? FileExists() : SaveError([NSError errorWithDomain:NSPOSIXErrorDomain code:code userInfo:nil].localizedDescription);
    }
    save.temporary = nil;
    return @{@"path":save.target.path};
}

- (void)cancelAll {
    [_saves removeAllObjects];
}
@end
