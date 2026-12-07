// R3 controller: read only an archive embedded at native build time.
// Included after the unchanged R2 extraction functions and original RunSemantic.
@interface ProbeController : UIViewController
@property(nonatomic,strong) UITextView *output;
@property(nonatomic) BOOL started;
@end
@implementation ProbeController
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor=UIColor.systemBackgroundColor;
    UILabel *title=[[UILabel alloc] init];
    title.text=@"SourceKit R3 · Bundled resources";
    title.font=[UIFont preferredFontForTextStyle:UIFontTextStyleHeadline];
    title.numberOfLines=0;
    self.output=[[UITextView alloc] init];
    self.output.editable=NO;
    self.output.font=[UIFont monospacedSystemFontOfSize:13 weight:UIFontWeightRegular];
    self.output.text=@"Preparing bundled SDK and Swift resources...";
    UIStackView *stack=[[UIStackView alloc] initWithArrangedSubviews:@[title,self.output]];
    stack.axis=UILayoutConstraintAxisVertical;stack.spacing=12;stack.translatesAutoresizingMaskIntoConstraints=NO;
    [self.view addSubview:stack];
    UILayoutGuide *g=self.view.safeAreaLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[[stack.topAnchor constraintEqualToAnchor:g.topAnchor constant:16],[stack.leadingAnchor constraintEqualToAnchor:g.leadingAnchor constant:16],[stack.trailingAnchor constraintEqualToAnchor:g.trailingAnchor constant:-16],[stack.bottomAnchor constraintEqualToAnchor:g.bottomAnchor constant:-16]]];
}
- (void)show:(NSString *)message {
    dispatch_async(dispatch_get_main_queue(),^{self.output.text=message;});
}
- (void)viewDidAppear:(BOOL)animated {
    [super viewDidAppear:animated];
    if(self.started)return;
    self.started=YES;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
        @autoreleasepool {
            NSURL *archive=[NSBundle.mainBundle.bundleURL URLByAppendingPathComponent:@"SourceKitInputs.zip" isDirectory:NO];
            struct stat metadata;
            if(lstat(archive.fileSystemRepresentation,&metadata)!=0 ||
                (metadata.st_mode&S_IFMT)!=S_IFREG || metadata.st_size<=0) {
                [self show:@"BUNDLE FAIL: SourceKitInputs.zip missing or empty. Put the V7.9 R1 ZIP in the R3 project's Resources folder before building."];return;
            }
            NSString *identity=[NSString stringWithFormat:@"%@:%llu:%lld:%ld",archive.path,(unsigned long long)metadata.st_size,(long long)metadata.st_mtimespec.tv_sec,metadata.st_mtimespec.tv_nsec];
            NSString *key=@"SourceKitR3BundledArchiveIdentity";
            NSURL *inputs=nil;
            BOOL reused=NO;
            if([[NSUserDefaults.standardUserDefaults stringForKey:key] isEqualToString:identity]) {
                inputs=SavedInputs(); reused=inputs!=nil;
            }
            if(!inputs) {
                [self show:@"BUNDLE PASS\nScanning bundled ZIP..."];
                NSString *failure=ImportZIP(archive,^(NSString *p){[self show:[@"BUNDLE PASS\n" stringByAppendingString:p]];},&inputs);
                if(failure || !inputs) {
                    [self show:[@"BUNDLE PASS\nIMPORT FAIL\n" stringByAppendingString:failure?:@"No resource pair imported."]];return;
                }
                [NSUserDefaults.standardUserDefaults setObject:identity forKey:key];
            }
            NSString *prefix=reused?@"BUNDLE PASS\nIMPORT PASS (saved resources)\n\n":@"BUNDLE PASS\nIMPORT PASS (fresh extraction)\n\n";
            [self show:[prefix stringByAppendingString:@"Running original semantic diagnostics..."]];
            NSString *report=RunSemantic(inputs);
            [self show:[prefix stringByAppendingString:report?:@"FAIL: no semantic report"]];
        }
    });
}
@end
