// Standalone service probe; no Nyxian code or user projects are used.
#import <UIKit/UIKit.h>
#import <dlfcn.h>
extern int V81ManifestProbe(void);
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
    int result=V81ManifestProbe();
    return [NSString stringWithFormat:@"%@\n%@\nScope: compiled native library API calls, not arbitrary manifest execution or package build.",name,result==0?@"PASS: native API semantics":@"FAIL: native API semantics"];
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
