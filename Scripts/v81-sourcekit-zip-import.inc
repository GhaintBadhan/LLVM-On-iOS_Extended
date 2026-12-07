// SourceKit R2: local, selective ZIP import. Included by Probe.m.
#import <sys/stat.h>
#import <fcntl.h>
#import <unistd.h>
#import <stdio.h>
#import <string.h>
#import "unzip.h"

static NSString * const ImportKey = @"SourceKitImportedResourceID";
static const unsigned long long ImportLimit = 32ULL * 1024 * 1024 * 1024;
static NSURL *ImportBase(void) {
    NSURL *u = [NSFileManager.defaultManager URLsForDirectory:NSApplicationSupportDirectory inDomains:NSUserDomainMask].firstObject;
    return [u URLByAppendingPathComponent:@"SourceKitInputs" isDirectory:YES];
}
static BOOL ValidInputs(NSURL *u) {
    if (!u) return NO;
    NSFileManager *fm=NSFileManager.defaultManager;
    return [fm fileExistsAtPath:[[u URLByAppendingPathComponent:@"SDK/iPhoneOS27.2.sdk/usr/lib/swift/Swift.swiftmodule"] path]]
        && [fm fileExistsAtPath:[[u URLByAppendingPathComponent:@"Toolchain/swift/iphoneos"] path]];
}
static NSURL *SavedInputs(void) {
    NSString *s=[NSUserDefaults.standardUserDefaults stringForKey:ImportKey];
    if (!s || ![[NSUUID alloc] initWithUUIDString:s]) return nil;
    NSURL *u=[ImportBase() URLByAppendingPathComponent:s isDirectory:YES];
    return ValidInputs(u) ? u : nil;
}
static NSString *EntryName(unzFile z, unz_file_info64 *info) {
    if (unzGetCurrentFileInfo64(z,info,NULL,0,NULL,0,NULL,0)!=UNZ_OK || info->size_filename==0 || info->size_filename>16384) return nil;
    char name[16385];
    if (unzGetCurrentFileInfo64(z,info,name,info->size_filename+1,NULL,0,NULL,0)!=UNZ_OK ||
        memchr(name,0,info->size_filename)!=NULL) return nil;
    NSString *s=[[NSString alloc] initWithBytes:name length:info->size_filename encoding:NSUTF8StringEncoding];
    if (!s || [s hasPrefix:@"/"] || [s containsString:@"\\"] || [s containsString:@":"]) return nil;
    NSArray<NSString *> *parts=[s componentsSeparatedByString:@"/"];
    for (NSUInteger i=0;i<parts.count;i++) {
        NSString *p=parts[i];
        if ([p isEqualToString:@"."] || [p isEqualToString:@".."] || (!p.length && i+1!=parts.count)) return nil;
    }
    return s;
}
static NSString *RootFor(NSString *name, NSString *marker) {
    NSRange r=[name rangeOfString:marker];
    if (r.location==NSNotFound || (r.location && [name characterAtIndex:r.location-1]!='/')) return nil;
    NSUInteger end=NSMaxRange(r);
    if (end<name.length && [name characterAtIndex:end]!='/') return nil;
    return [name substringToIndex:r.location];
}
static BOOL Selected(NSString *name, NSString *prefix) {
    if (![name hasPrefix:prefix]) return NO;
    NSString *r=[name substringFromIndex:prefix.length];
    return [r hasPrefix:@"SDK/iPhoneOS27.2.sdk/"] || [r hasPrefix:@"Toolchain/swift/"];
}
static NSString *ImportZIP(NSURL *zip, void (^progress)(NSString *), NSURL **result) {
    *result=nil;
    NSFileManager *fm=NSFileManager.defaultManager;
    NSError *error=nil;
    if (![fm createDirectoryAtURL:ImportBase() withIntermediateDirectories:YES attributes:nil error:&error]) return error.localizedDescription;
    unzFile z=unzOpen64(zip.fileSystemRepresentation);
    if (!z) return @"ZIP ERROR: cannot open archive (only ordinary ZIP/ZIP64 supported).";
    NSURL *stage=nil;
    @try {
        unz_global_info64 gi;
        if (unzGetGlobalInfo64(z,&gi)!=UNZ_OK || !gi.number_entry || gi.number_entry>300000) return @"ZIP ERROR: invalid or excessive entry count.";
        NSMutableSet<NSString *> *sdkRoots=[NSMutableSet set], *swiftRoots=[NSMutableSet set];
        int rc=unzGoToFirstFile(z);
        for (ZPOS64_T i=0;i<gi.number_entry;i++) { @autoreleasepool {
            unz_file_info64 info;
            NSString *name=rc==UNZ_OK?EntryName(z,&info):nil;
            if (!name) return @"ZIP ERROR: invalid, unsafe or non-UTF-8 entry path.";
            if (![name hasPrefix:@"__MACOSX/"]) {
                NSString *s=RootFor(name,@"SDK/iPhoneOS27.2.sdk/usr/lib/swift/Swift.swiftmodule");
                NSString *t=RootFor(name,@"Toolchain/swift/iphoneos");
                if (s) [sdkRoots addObject:s];
                if (t) [swiftRoots addObject:t];
            }
            rc=unzGoToNextFile(z);
        }}
        if (rc!=UNZ_END_OF_LIST_OF_FILE) return @"ZIP ERROR: inconsistent central directory.";
        [sdkRoots intersectSet:swiftRoots];
        if (sdkRoots.count!=1) return sdkRoots.count ? @"INPUT ERROR: multiple SDK/toolchain pairs. Import one Inputs ZIP." : @"INPUT ERROR: no matching iPhoneOS27.2 SDK and Toolchain/swift/iphoneos pair.";
        NSString *prefix=sdkRoots.anyObject;
        unsigned long long total=0;
        NSUInteger count=0;
        NSMutableSet<NSString *> *seen=[NSMutableSet set];
        rc=unzGoToFirstFile(z);
        for (ZPOS64_T i=0;i<gi.number_entry;i++) { @autoreleasepool {
            unz_file_info64 info;
            NSString *name=rc==UNZ_OK?EntryName(z,&info):nil;
            if (!name) return @"ZIP ERROR: invalid entry.";
            if (Selected(name,prefix)) {
                NSString *rel=[name substringFromIndex:prefix.length];
                BOOL dir=[rel hasSuffix:@"/"];
                NSString *key=[(dir?[rel substringToIndex:rel.length-1]:rel) precomposedStringWithCanonicalMapping].lowercaseString;
                unsigned mode=(unsigned)(info.external_fa>>16)&S_IFMT;
                if ([seen containsObject:key] || (info.flag&1) ||
                    (mode && mode!=(dir?S_IFDIR:S_IFREG)) ||
                    (info.compression_method!=0 && info.compression_method!=Z_DEFLATED) ||
                    (dir && info.uncompressed_size!=0))
                    return [NSString stringWithFormat:@"ZIP ERROR: duplicate, encrypted, special or unsupported entry: %@",rel];
                [seen addObject:key];
                if (info.uncompressed_size>ImportLimit-total) return @"ZIP ERROR: selected data exceeds 32 GiB.";
                total+=info.uncompressed_size; count++;
            }
            rc=unzGoToNextFile(z);
        }}
        if (rc!=UNZ_END_OF_LIST_OF_FILE || !count || !total) return @"ZIP ERROR: empty or inconsistent resource selection.";
        NSDictionary *space=[fm attributesOfFileSystemForPath:ImportBase().path error:&error];
        NSNumber *freeBytes=space[NSFileSystemFreeSize];
        if (!freeBytes || freeBytes.unsignedLongLongValue<total+512ULL*1024*1024)
            return [NSString stringWithFormat:@"STORAGE ERROR: need %.2f GiB plus 512 MiB reserve.",total/1073741824.0];
        NSString *identifier=NSUUID.UUID.UUIDString;
        stage=[ImportBase() URLByAppendingPathComponent:identifier isDirectory:YES];
        if (![fm createDirectoryAtURL:stage withIntermediateDirectories:NO attributes:nil error:&error]) return error.localizedDescription;
        [stage setResourceValue:@YES forKey:NSURLIsExcludedFromBackupKey error:nil];
        rc=unzGoToFirstFile(z);
        unsigned long long done=0;
        NSUInteger completed=0;
        unsigned char buf[65536];
        for (ZPOS64_T i=0;i<gi.number_entry;i++) { @autoreleasepool {
            unz_file_info64 info;
            NSString *name=rc==UNZ_OK?EntryName(z,&info):nil;
            if (!name) return @"ZIP ERROR: invalid entry during extraction.";
            if (Selected(name,prefix)) {
                NSString *rel=[name substringFromIndex:prefix.length];
                BOOL dir=[rel hasSuffix:@"/"];
                NSURL *dst=[stage URLByAppendingPathComponent:rel isDirectory:dir];
                NSURL *parent=dir?dst:[dst URLByDeletingLastPathComponent];
                if (![fm createDirectoryAtURL:parent withIntermediateDirectories:YES attributes:nil error:&error]) return error.localizedDescription;
                if (!dir) {
                    if (unzOpenCurrentFile(z)!=UNZ_OK) return [@"ZIP ERROR: cannot decode " stringByAppendingString:rel];
                    int fd=open(dst.fileSystemRepresentation,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600);
                    if (fd<0) { unzCloseCurrentFile(z); return [@"ZIP ERROR: cannot create " stringByAppendingString:rel]; }
                    FILE *f=fdopen(fd,"wb");
                    if (!f) { close(fd); unzCloseCurrentFile(z); return @"ZIP ERROR: cannot open output stream."; }
                    int n=0; unsigned long long written=0; BOOL ok=YES;
                    while ((n=unzReadCurrentFile(z,buf,sizeof(buf)))>0) {
                        if ((unsigned)n>info.uncompressed_size-written || fwrite(buf,1,(size_t)n,f)!=(size_t)n) {ok=NO;break;}
                        written+=(unsigned)n;
                    }
                    if (n<0 || written!=info.uncompressed_size) ok=NO;
                    if (fclose(f)!=0) ok=NO;
                    if (unzCloseCurrentFile(z)!=UNZ_OK) ok=NO;
                    if (!ok) return [@"ZIP ERROR: size, CRC or write failure: " stringByAppendingString:rel];
                    done+=written;
                }
                completed++;
                if (completed%128==0 || completed==count) progress([NSString stringWithFormat:@"Extracting %lu/%lu entries (%.0f%%)",(unsigned long)completed,(unsigned long)count,100.0*done/total]);
            }
            rc=unzGoToNextFile(z);
        }}
        if (rc!=UNZ_END_OF_LIST_OF_FILE || done!=total || completed!=count || !ValidInputs(stage)) return @"INPUT ERROR: incomplete extracted resources.";
        NSURL *old=SavedInputs();
        [NSUserDefaults.standardUserDefaults setObject:identifier forKey:ImportKey];
        *result=stage;
        stage=nil;
        if (old) [fm removeItemAtURL:old error:nil];
        return nil;
    } @finally {
        unzClose(z);
        if (stage) [fm removeItemAtURL:stage error:nil];
    }
}

@interface ProbeController : UIViewController <UIDocumentPickerDelegate>
@property(nonatomic,strong) UITextView *output;
@property(nonatomic,strong) UIButton *pickButton;
@property(nonatomic,strong) UIButton *localButton;
@property(nonatomic,strong) UIButton *runButton;
@property(nonatomic,strong) UIButton *removeButton;
@property(nonatomic) BOOL busy;
@end
@implementation ProbeController
- (UIButton *)button:(NSString *)title action:(SEL)action {
    UIButton *b=[UIButton buttonWithType:UIButtonTypeSystem];
    [b setTitle:title forState:UIControlStateNormal];
    [b addTarget:self action:action forControlEvents:UIControlEventTouchUpInside];
    return b;
}
- (void)refresh {
    self.pickButton.enabled=self.localButton.enabled=!self.busy;
    self.runButton.enabled=self.removeButton.enabled=!self.busy && SavedInputs()!=nil;
}
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor=UIColor.systemBackgroundColor;
    self.pickButton=[self button:@"Select ZIP file" action:@selector(pick)];
    self.localButton=[self button:@"Import ZIP from Documents" action:@selector(local)];
    self.runButton=[self button:@"Run saved SourceKit probe" action:@selector(runSaved)];
    self.removeButton=[self button:@"Remove imported resources" action:@selector(removeSaved)];
    self.output=[[UITextView alloc] init]; self.output.editable=NO;
    self.output.font=[UIFont monospacedSystemFontOfSize:13 weight:UIFontWeightRegular];
    self.output.text=SavedInputs()?@"Saved resources available. Run the probe or import a replacement.":@"Choose Nyxian.zip or Inputs.zip. If the picker fails, copy one ZIP into this app's Files folder and tap Import ZIP from Documents. Only the matching SDK and Swift resources are extracted.";
    UIStackView *stack=[[UIStackView alloc] initWithArrangedSubviews:@[self.pickButton,self.localButton,self.runButton,self.removeButton,self.output]];
    stack.axis=UILayoutConstraintAxisVertical; stack.spacing=8; stack.translatesAutoresizingMaskIntoConstraints=NO;
    [self.view addSubview:stack];
    UILayoutGuide *g=self.view.safeAreaLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[[stack.topAnchor constraintEqualToAnchor:g.topAnchor constant:16],[stack.leadingAnchor constraintEqualToAnchor:g.leadingAnchor constant:16],[stack.trailingAnchor constraintEqualToAnchor:g.trailingAnchor constant:-16],[stack.bottomAnchor constraintEqualToAnchor:g.bottomAnchor constant:-16]]];
    [self refresh];
}
- (void)pick {
    if(self.busy) return;
    UIDocumentPickerViewController *p=[[UIDocumentPickerViewController alloc] initForOpeningContentTypes:@[UTTypeZIP] asCopy:NO];
    p.allowsMultipleSelection=NO; p.delegate=self;
    [self presentViewController:p animated:YES completion:nil];
}
- (void)documentPickerWasCancelled:(UIDocumentPickerViewController *)controller {
    self.output.text=@"Import cancelled. Saved resources are unchanged.";
}
- (void)documentPicker:(UIDocumentPickerViewController *)controller didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls {
    if(urls.firstObject) [self importURL:urls.firstObject coordinated:YES];
}
- (void)local {
    if(self.busy) return;
    NSURL *d=[NSFileManager.defaultManager URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask].firstObject;
    NSError *error=nil;
    NSArray *files=[NSFileManager.defaultManager contentsOfDirectoryAtURL:d includingPropertiesForKeys:@[NSURLIsRegularFileKey] options:NSDirectoryEnumerationSkipsHiddenFiles error:&error];
    if(!files) { self.output.text=error.localizedDescription; return; }
    NSMutableArray<NSURL *> *zips=[NSMutableArray array];
    for(NSURL *u in files) {
        NSNumber *regular=nil;
        [u getResourceValue:&regular forKey:NSURLIsRegularFileKey error:nil];
        if(regular.boolValue && [u.pathExtension.lowercaseString isEqualToString:@"zip"]) [zips addObject:u];
    }
    if(zips.count!=1) { self.output.text=@"Place exactly one ZIP in On My iPhone/V81NativeSourceKitR2, then retry.";return; }
    [self importURL:zips.firstObject coordinated:NO];
}
- (void)finish:(NSString *)message {
    dispatch_async(dispatch_get_main_queue(),^{self.output.text=message;self.busy=NO;[self refresh];});
}
- (void)importURL:(NSURL *)url coordinated:(BOOL)coordinated {
    if(self.busy) return;
    self.busy=YES;[self refresh];self.output.text=@"Scanning ZIP resource paths...";
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        @autoreleasepool {
            BOOL scoped=[url startAccessingSecurityScopedResource];
            @try {
                __block NSURL *inputs=nil;
                __block NSString *failure=nil;
                void (^read)(NSURL *)=^(NSURL *u){
                    NSURL *imported=nil;
                    failure=ImportZIP(u,^(NSString *p){dispatch_async(dispatch_get_main_queue(),^{self.output.text=p;});},&imported);
                    inputs=imported;
                };
                if(coordinated) {
                    NSError *e=nil;
                    NSFileCoordinator *c=[[NSFileCoordinator alloc] initWithFilePresenter:nil];
                    [c coordinateReadingItemAtURL:url options:NSFileCoordinatorReadingWithoutChanges error:&e byAccessor:read];
                    if(e) failure=e.localizedDescription;
                } else read(url);
                if(failure || !inputs) { [self finish:failure?:@"ZIP ERROR: no resources imported."];return; }
                dispatch_async(dispatch_get_main_queue(),^{self.output.text=@"ZIP import passed. Running SourceKit semantic diagnostics...";});
                [self finish:RunSemantic(inputs)];
            } @finally {if(scoped) [url stopAccessingSecurityScopedResource];}
        }
    });
}
- (void)runSaved {
    NSURL *u=SavedInputs();
    if(self.busy || !u) return;
    self.busy=YES;[self refresh];self.output.text=@"Running saved SourceKit semantic diagnostics...";
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{@autoreleasepool {[self finish:RunSemantic(u)];}});
}
- (void)removeSaved {
    if(self.busy) return;
    NSURL *u=SavedInputs(); NSError *error=nil;
    if(u && ![NSFileManager.defaultManager removeItemAtURL:u error:&error]) {self.output.text=error.localizedDescription;return;}
    [NSUserDefaults.standardUserDefaults removeObjectForKey:ImportKey];
    self.output.text=@"Imported resources removed. Original ZIP unchanged."; [self refresh];
}
@end
