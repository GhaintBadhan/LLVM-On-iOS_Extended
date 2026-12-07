// Standalone service probe; no Nyxian code or user projects are used.
#import <UIKit/UIKit.h>
#import <dlfcn.h>
#if PROBE_SOURCEKIT
#include <sourcekitd/sourcekitd.h>
#endif
#ifndef PROBE_NAME
#error Missing probe name
#endif
static NSString *RunProbe(void) {
    NSString *name = @PROBE_NAME;
    NSString *path = [[[NSBundle mainBundle] privateFrameworksPath] stringByAppendingPathComponent:@PROBE_BINARY];
    void *handle = dlopen(path.fileSystemRepresentation, RTLD_NOW | RTLD_LOCAL);
    if (!handle) {
        const char *error = dlerror();
        return [NSString stringWithFormat:@"%@\nFAIL: dyld load\n%s", name, error ?: "unknown"];
    }
#if PROBE_SOURCEKIT
    // Resolve the exact public declarations from the producer's own header.
#define RESOLVE(f) __typeof__(&f) p_##f = (__typeof__(&f))dlsym(handle, #f); if (!p_##f) return @"FAIL: missing " @#f;
    RESOLVE(sourcekitd_initialize)
    RESOLVE(sourcekitd_shutdown)
    RESOLVE(sourcekitd_uid_get_from_cstr)
    RESOLVE(sourcekitd_request_dictionary_create)
    RESOLVE(sourcekitd_request_dictionary_set_uid)
    RESOLVE(sourcekitd_request_dictionary_set_string)
    RESOLVE(sourcekitd_request_dictionary_set_int64)
    RESOLVE(sourcekitd_send_request_sync)
    RESOLVE(sourcekitd_response_is_error)
    RESOLVE(sourcekitd_response_description_copy)
    RESOLVE(sourcekitd_response_dispose)
    RESOLVE(sourcekitd_request_release)
#undef RESOLVE
    NSMutableString *report = [NSMutableString stringWithString:@"PASS: dyld and SourceKit API symbols\n"];
    p_sourcekitd_initialize();
    [report appendString:@"PASS: initialize returned\n"];
#define UID(s) p_sourcekitd_uid_get_from_cstr(s)
    BOOL allOK = YES;
    NSString *file = [NSTemporaryDirectory() stringByAppendingPathComponent:@"V80Probe.swift"];
    const char *requests[] = {"source.request.protocol_version", "source.request.editor.open", "source.request.editor.close"};
    for (unsigned i = 0; i < 3; ++i) {
        sourcekitd_object_t req = p_sourcekitd_request_dictionary_create(NULL, NULL, 0);
        if (!req) { [report appendString:@"FAIL: request allocation\n"]; allOK = NO; break; }
        p_sourcekitd_request_dictionary_set_uid(req, UID("key.request"), UID(requests[i]));
        if (i) p_sourcekitd_request_dictionary_set_string(req, UID("key.name"), file.fileSystemRepresentation);
        if (i == 1) {
            p_sourcekitd_request_dictionary_set_string(req, UID("key.sourcetext"), "func probe() -> Int { return 42 }\n");
            p_sourcekitd_request_dictionary_set_int64(req, UID("key.enablesyntaxmap"), 1);
            p_sourcekitd_request_dictionary_set_int64(req, UID("key.enablesubstructure"), 1);
            p_sourcekitd_request_dictionary_set_int64(req, UID("key.syntactic_only"), 1);
        }
        sourcekitd_response_t response = p_sourcekitd_send_request_sync(req);
        p_sourcekitd_request_release(req);
        BOOL ok = response && !p_sourcekitd_response_is_error(response);
        [report appendFormat:@"\n%s: %s\n", requests[i], ok ? "PASS" : "FAIL"];
        if (response) {
            char *description = p_sourcekitd_response_description_copy(response);
            if (description) {
                NSString *s = [NSString stringWithUTF8String:description] ?: @"<non-UTF8 response>";
                [report appendString:[s substringToIndex:MIN(s.length, 6000)]];
                free(description);
            }
            p_sourcekitd_response_dispose(response);
        }
        if (!ok) { allOK = NO; break; }
    }
#undef UID
    p_sourcekitd_shutdown();
    [report appendFormat:@"\n\n%@\nScope: protocol + editor request smoke test, not full diagnostics or IDE integration.", allOK ? @"PASS: SourceKit request smoke" : @"FAIL: SourceKit request smoke"];
    return report;
#else
    // Deliberately never co-load the overlapping SwiftPM products.
    // Successful loading is NOT manifest evaluation, resolution or compilation.
    return [NSString stringWithFormat:@"%@\nPASS: dyld RTLD_NOW load\nFull package execution: NOT TESTED", name];
#endif
}
@interface ProbeController : UIViewController
@property(nonatomic,strong) UITextView *output;
@end
@implementation ProbeController
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    UIButton *button = [UIButton buttonWithType:UIButtonTypeSystem];
    [button setTitle:@"Run isolated service probe" forState:UIControlStateNormal];
    [button addTarget:self action:@selector(run:) forControlEvents:UIControlEventTouchUpInside];
    self.output = [[UITextView alloc] init];
    self.output.editable = NO;
    self.output.font = [UIFont monospacedSystemFontOfSize:13 weight:UIFontWeightRegular];
    self.output.text = [NSString stringWithFormat:@"%@\nTap Run. If the app closes, stalls or is killed, record a failure. Nyxian is not modified.", @PROBE_NAME];
    UIStackView *stack = [[UIStackView alloc] initWithArrangedSubviews:@[button,self.output]];
    stack.axis = UILayoutConstraintAxisVertical; stack.spacing = 12; stack.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:stack];
    UILayoutGuide *g = self.view.safeAreaLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[[stack.topAnchor constraintEqualToAnchor:g.topAnchor constant:16],[stack.leadingAnchor constraintEqualToAnchor:g.leadingAnchor constant:16],[stack.trailingAnchor constraintEqualToAnchor:g.trailingAnchor constant:-16],[stack.bottomAnchor constraintEqualToAnchor:g.bottomAnchor constant:-16]]];
}
- (void)run:(UIButton *)sender {
    sender.enabled = NO; // one initialization / product per process
    self.output.text = @"Running... If this app closes or stalls, record failure.";
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        @autoreleasepool {
            NSString *result = RunProbe();
            dispatch_async(dispatch_get_main_queue(), ^{ self.output.text = result; });
        }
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
