#import "../native/StructureSave.h"
#import <assert.h>

NSString *AtomLensText(NSString *zh, NSString *en) { return en; }

static void exercise(NSURL *directory) {
    AtomLensStructureSaves *saves = [AtomLensStructureSaves new];
    NSString *name = @"水.lammpstrj.gz";
    NSURL *target = [directory URLByAppendingPathComponent:name];
    NSFileManager *manager = NSFileManager.defaultManager;
    for (NSString *bad in @[@".profile", @"../unsafe.xyz", @"document.command", @"arbitrary.json", @"fake.lens.json.command", @"POSCAR.command", @"x.zip", @"file.gz"])
        assert(![AtomLensStructureSaves validName:bad byteCount:@4]);
    assert(![AtomLensStructureSaves validName:name byteCount:@YES]);
    assert([AtomLensStructureSaves validName:name byteCount:@4]);
    assert([AtomLensStructureSaves validName:@"POSCAR" byteCount:@42]);
    assert([AtomLensStructureSaves validName:@"曲线.lens.json" byteCount:@42]);
    assert([AtomLensStructureSaves validName:@"POSCAR_2" byteCount:@42]);
    assert([AtomLensStructureSaves validName:@"CONTCAR-opt" byteCount:@42]);
    assert([saves begin:target name:@"x.vasp" byteCount:@4][@"error"]);
    NSString *handle = [saves begin:target name:name byteCount:@4][@"handle"];
    assert(handle);
    NSDictionary *part = @{@"handle":handle, @"offset":@0, @"data":@"H4s="};
    assert([saves process:@"structureAppend" request:part][@"next"]);
    assert([saves process:@"structureAppend" request:part][@"error"]);
    assert([saves process:@"structureFinish" request:part][@"error"]);
    assert(![manager fileExistsAtPath:target.path]);
    NSDictionary *last = @{@"handle":handle, @"offset":@2, @"data":@"CAA="};
    assert([[saves process:@"structureAppend" request:last][@"next"] isEqual:@4]);
    assert([[saves process:@"structureFinish" request:last][@"path"] isEqual:target.path]);
    NSData *bytes = [NSData dataWithContentsOfURL:target];
    assert([bytes isEqualToData:[NSData dataWithBytes:"\x1f\x8b\x08\x00" length:4]]);
    assert([saves begin:target name:name byteCount:@4][@"error"]);
    NSURL *other = [directory URLByAppendingPathComponent:@"other.xyz"];
    for (int i = 0; i < 3; i++) {
        @autoreleasepool {
            NSString *token = [saves begin:other name:@"run.xyz" byteCount:@2][@"handle"];
            assert(token);
            NSDictionary *data = @{@"handle":token, @"offset":@0, @"data":@"T0s="};
            assert([saves process:@"structureAppend" request:data][@"next"]);
            if (i == 0) assert([saves process:@"structureCancel" request:data][@"cancelled"]);
            if (i == 1) [saves cancelAll];
            if (i == 2) {
                assert([manager createSymbolicLinkAtURL:other withDestinationURL:target error:nil]);
                assert([saves process:@"structureFinish" request:data][@"error"]);
                assert([[NSData dataWithContentsOfURL:target] isEqualToData:bytes]);
                assert([manager removeItemAtURL:other error:nil]);
            }
        }
        assert([manager contentsOfDirectoryAtPath:directory.path error:nil].count == 1);
    }
}

int main(void) {
    @autoreleasepool {
        NSURL *directory = [NSURL fileURLWithPath:[NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString]];
        NSFileManager *manager = NSFileManager.defaultManager;
        assert([manager createDirectoryAtURL:directory withIntermediateDirectories:NO attributes:nil error:nil]);
        @try { exercise(directory); }
        @finally { [manager removeItemAtURL:directory error:nil]; }
        puts("Native save checks passed, including cancellation, exclusive publish and racing symlink.");
    }
    return 0;
}
