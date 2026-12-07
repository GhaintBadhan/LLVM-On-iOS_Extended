#import <UIKit/UIKit.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#import <dlfcn.h>
#include <sourcekitd/sourcekitd.h>

// Read-only SDK/resource access. Synthetic sources and caches stay in this app.
static NSString *RunSemantic(NSURL *inputs) {
    BOOL scoped = [inputs startAccessingSecurityScopedResource];
    @try {
        NSFileManager *fm = NSFileManager.defaultManager;
        NSURL *sdk = [inputs URLByAppendingPathComponent:@"SDK/iPhoneOS27.2.sdk"];
        NSURL *resources = [inputs URLByAppendingPathComponent:@"Toolchain/swift"];
        if (![fm fileExistsAtPath:[[sdk URLByAppendingPathComponent:@"usr/lib/swift/Swift.swiftmodule"] path]] ||
            ![fm fileExistsAtPath:resources.path])
            return @"INPUT ERROR: select Nyxian/Config/Inputs from the extracted V7.9 R1 project. SDK and Toolchain/swift are both required.";
        NSURL *work = [[NSURL fileURLWithPath:NSTemporaryDirectory() isDirectory:YES] URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES];
        NSError *error = nil;
        if (![fm createDirectoryAtURL:work withIntermediateDirectories:YES attributes:nil error:&error]) return error.description;
        NSString *file = [[work URLByAppendingPathComponent:@"Probe.swift"] path];
        NSString *cache = [[work URLByAppendingPathComponent:@"ModuleCache"] path];
        NSString *framework = [NSBundle.mainBundle.privateFrameworksPath stringByAppendingPathComponent:@"sourcekitdInProc.framework/sourcekitdInProc"];
        void *handle = dlopen(framework.fileSystemRepresentation, RTLD_NOW | RTLD_LOCAL);
        if (!handle) return [NSString stringWithFormat:@"FAIL: dyld %s", dlerror()];
#define R(f) __typeof__(&f) p_##f = (__typeof__(&f))dlsym(handle,#f); if (!p_##f) return @"FAIL: missing API " @#f;
        R(sourcekitd_initialize)
        R(sourcekitd_shutdown)
        R(sourcekitd_uid_get_from_cstr)
        R(sourcekitd_uid_get_string_ptr)
        R(sourcekitd_request_dictionary_create)
        R(sourcekitd_request_dictionary_set_uid)
        R(sourcekitd_request_dictionary_set_string)
        R(sourcekitd_request_dictionary_set_int64)
        R(sourcekitd_request_dictionary_set_value)
        R(sourcekitd_request_array_create)
        R(sourcekitd_request_array_set_string)
        R(sourcekitd_request_release)
        R(sourcekitd_send_request_sync)
        R(sourcekitd_response_is_error)
        R(sourcekitd_response_description_copy)
        R(sourcekitd_response_dispose)
        R(sourcekitd_response_get_value)
        R(sourcekitd_variant_get_type)
        R(sourcekitd_variant_dictionary_get_value)
        R(sourcekitd_variant_dictionary_get_uid)
        R(sourcekitd_variant_dictionary_get_string)
        R(sourcekitd_variant_array_get_count)
        R(sourcekitd_variant_array_get_value)
#undef R
#define UID(s) p_sourcekitd_uid_get_from_cstr(s)
        NSArray<NSString *> *args = @[@"-target",@"arm64-apple-ios18.0",@"-sdk",sdk.path,@"-resource-dir",resources.path,@"-module-cache-path",cache,@"-module-name",@"V81Probe",file];
        sourcekitd_object_t (^request)(const char *, NSString *) = ^sourcekitd_object_t(const char *kind, NSString *source) {
            sourcekitd_object_t q = p_sourcekitd_request_dictionary_create(NULL,NULL,0);
            p_sourcekitd_request_dictionary_set_uid(q,UID("key.request"),UID(kind));
            p_sourcekitd_request_dictionary_set_string(q,UID("key.name"),file.UTF8String);
            p_sourcekitd_request_dictionary_set_string(q,UID("key.sourcefile"),file.UTF8String);
            if (source) p_sourcekitd_request_dictionary_set_string(q,UID("key.sourcetext"),source.UTF8String);
            sourcekitd_object_t a = p_sourcekitd_request_array_create(NULL,0);
            for (NSUInteger i=0;i<args.count;i++) p_sourcekitd_request_array_set_string(a,i,args[i].UTF8String);
            p_sourcekitd_request_dictionary_set_value(q,UID("key.compilerargs"),a);
            p_sourcekitd_request_release(a);
            return q;
        };
        NSMutableString *log = [NSMutableString stringWithString:@"V8.1 SourceKit functional probe\n"];
        NSString *valid = @"func v81Value() -> Int { return 42 }\n";
        NSString *invalid = @"func v81Value() -> Int { return \"invalid\" }\n";
        if (![valid writeToFile:file atomically:YES encoding:NSUTF8StringEncoding error:&error]) return error.description;
        p_sourcekitd_initialize();
        BOOL (^send)(sourcekitd_object_t, NSString *, BOOL (^)(sourcekitd_variant_t)) = ^BOOL(sourcekitd_object_t q, NSString *label, BOOL (^check)(sourcekitd_variant_t)) {
            sourcekitd_response_t response=p_sourcekitd_send_request_sync(q);
            p_sourcekitd_request_release(q);
            BOOL ok=response && !p_sourcekitd_response_is_error(response);
            if (ok && check) ok=check(p_sourcekitd_response_get_value(response));
            [log appendFormat:@"%@: %@\n",label,ok?@"PASS":@"FAIL"];
            if (!ok && response) {
                char *d=p_sourcekitd_response_description_copy(response);
                if (d) { NSString *s=[NSString stringWithUTF8String:d]; if(s) [log appendFormat:@"%@\n",[s substringToIndex:MIN(s.length,5000)]]; free(d); }
            }
            if(response) p_sourcekitd_response_dispose(response);
            return ok;
        };
        // Accept only genuine semantic success, never an empty response to a failed SDK setup.
        BOOL (^diagnostics)(NSString *, BOOL) = ^BOOL(NSString *label, BOOL expectMismatch) {
            return send(request("source.request.diagnostics",nil),label,^BOOL(sourcekitd_variant_t v) {
                sourcekitd_variant_t array=p_sourcekitd_variant_dictionary_get_value(v,UID("key.diagnostics"));
                sourcekitd_variant_type_t type=p_sourcekitd_variant_get_type(array);
                if(type!=SOURCEKITD_VARIANT_TYPE_ARRAY && type!=SOURCEKITD_VARIANT_TYPE_NULL) return NO;
                size_t errors=0, matches=0;
                if(type==SOURCEKITD_VARIANT_TYPE_ARRAY) for(size_t i=0;i<p_sourcekitd_variant_array_get_count(array);i++) {
                    sourcekitd_variant_t item=p_sourcekitd_variant_array_get_value(array,i);
                    sourcekitd_uid_t sev=p_sourcekitd_variant_dictionary_get_uid(item,UID("key.severity"));
                    const char *s=sev?p_sourcekitd_uid_get_string_ptr(sev):NULL;
                    if(!s || strcmp(s,"source.diagnostic.severity.error")!=0) continue;
                    errors++;
                    const char *d=p_sourcekitd_variant_dictionary_get_string(item,UID("key.description"));
                    if(d && strstr(d,"String") && strstr(d,"Int")) matches++;
                    [log appendFormat:@"  error: %s\n",d?d:"<missing diagnostic text>"];
                }
                return expectMismatch ? (errors==1 && matches==1) : errors==0;
            });
        };
        BOOL ok=send(request("source.request.editor.open",valid),@"Editor open",nil);
        if(ok) ok=diagnostics(@"Valid semantic diagnostics",NO);
        if(ok) {
            sourcekitd_object_t q=request("source.request.editor.replacetext",invalid);
            p_sourcekitd_request_dictionary_set_int64(q,UID("key.offset"),0);
            p_sourcekitd_request_dictionary_set_int64(q,UID("key.length"),[valid lengthOfBytesUsingEncoding:NSUTF8StringEncoding]);
            ok=send(q,@"Incremental edit to invalid source",nil);
            if(ok) ok=diagnostics(@"String-to-Int semantic error",YES);
        }
        if(ok) {
            sourcekitd_object_t q=request("source.request.editor.replacetext",valid);
            p_sourcekitd_request_dictionary_set_int64(q,UID("key.offset"),0);
            p_sourcekitd_request_dictionary_set_int64(q,UID("key.length"),[invalid lengthOfBytesUsingEncoding:NSUTF8StringEncoding]);
            ok=send(q,@"Incremental repair",nil);
            if(ok) ok=diagnostics(@"Diagnostics cleared",NO);
        }
        BOOL closed=send(request("source.request.editor.close",nil),@"Editor close",nil);
        p_sourcekitd_shutdown();
        [log appendFormat:@"\n%@\nSemantic diagnostics only; IDE integration not tested.",ok&&closed?@"PASS: SourceKit functional probe":@"FAIL: SourceKit functional probe"];
#undef UID
        [fm removeItemAtURL:work error:nil];
        return log;
    } @finally { if(scoped) [inputs stopAccessingSecurityScopedResource]; }
}

@interface ProbeController : UIViewController <UIDocumentPickerDelegate>
@property(nonatomic,strong) UITextView *output;
@property(nonatomic,strong) UIButton *button;
@end
@implementation ProbeController
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor=UIColor.systemBackgroundColor;
    self.button=[UIButton buttonWithType:UIButtonTypeSystem];
    [self.button setTitle:@"Select Nyxian Config/Inputs folder" forState:UIControlStateNormal];
    [self.button addTarget:self action:@selector(pick) forControlEvents:UIControlEventTouchUpInside];
    self.output=[[UITextView alloc] init];
    self.output.editable=NO;
    self.output.font=[UIFont monospacedSystemFontOfSize:13 weight:UIFontWeightRegular];
    self.output.text=@"Select Config/Inputs in your extracted R1 project (contains SDK and Toolchain). No Nyxian files are modified. Report a crash or stall as a failure.";
    UIStackView *stack=[[UIStackView alloc] initWithArrangedSubviews:@[self.button,self.output]];
    stack.axis=UILayoutConstraintAxisVertical; stack.spacing=12; stack.translatesAutoresizingMaskIntoConstraints=NO;
    [self.view addSubview:stack];
    UILayoutGuide *g=self.view.safeAreaLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[[stack.topAnchor constraintEqualToAnchor:g.topAnchor constant:16],[stack.leadingAnchor constraintEqualToAnchor:g.leadingAnchor constant:16],[stack.trailingAnchor constraintEqualToAnchor:g.trailingAnchor constant:-16],[stack.bottomAnchor constraintEqualToAnchor:g.bottomAnchor constant:-16]]];
}
- (void)pick {
    UIDocumentPickerViewController *p=[[UIDocumentPickerViewController alloc] initForOpeningContentTypes:@[UTTypeFolder] asCopy:NO];
    p.delegate=self;
    [self presentViewController:p animated:YES completion:nil];
}
- (void)documentPicker:(UIDocumentPickerViewController *)controller didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls {
    NSURL *url=urls.firstObject;
    if(!url) return;
    self.button.enabled=NO;
    self.output.text=@"Running semantic tests. A stall or unexpected exit is a failure.";
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        @autoreleasepool { NSString *result=RunSemantic(url); dispatch_async(dispatch_get_main_queue(), ^{ self.output.text=result; }); }
    });
}
@end
@interface ProbeScene : UIResponder <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@end
@implementation ProbeScene
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    if (![scene isKindOfClass:UIWindowScene.class]) return;
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [[ProbeController alloc] init];
    [self.window makeKeyAndVisible];
}
@end
@interface ProbeApp : UIResponder <UIApplicationDelegate>
@end
@implementation ProbeApp
@end
int main(int argc, char **argv) {
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, NSStringFromClass(ProbeApp.class)); }
}
