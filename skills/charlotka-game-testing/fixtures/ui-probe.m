/* MPL-2.0. An original minimal UIKit probe; no Apple implementation is included. */
typedef signed char BOOL;
typedef unsigned int NSUInteger;
typedef struct { float x, y; } CGPoint;
typedef struct { float width, height; } CGSize;
typedef struct { CGPoint origin; CGSize size; } CGRect;
@interface NSObject { Class isa; }
+ (id)alloc;
- (id)init;
@end
@interface NSString : NSObject @end
@interface UIColor : NSObject
+ (id)colorWithRed:(float)r green:(float)g blue:(float)b alpha:(float)a;
@end
@interface UIView : NSObject
- (id)initWithFrame:(CGRect)frame;
- (void)setBackgroundColor:(UIColor *)color;
- (void)addSubview:(UIView *)view;
- (void)setFrame:(CGRect)frame;
@end
@interface UIWindow : UIView
- (void)makeKeyAndVisible;
@end
@interface UIButton : UIView
+ (id)buttonWithType:(NSUInteger)type;
- (void)setTitle:(NSString *)title forState:(NSUInteger)state;
- (void)addTarget:(id)target action:(SEL)action forControlEvents:(NSUInteger)events;
@end
extern int UIApplicationMain(int, char **, NSString *, NSString *);
@interface ProbeDelegate : NSObject { UIWindow *window; UIView *surface; UIButton *button; }
@end
@implementation ProbeDelegate
- (void)applicationDidFinishLaunching:(id)application {
    (void)application;
    CGRect full = {{0, 0}, {320, 480}};
    window = [[UIWindow alloc] initWithFrame:full];
    surface = [[UIView alloc] initWithFrame:full];
    [surface setBackgroundColor:[UIColor colorWithRed:0.1f green:0.2f blue:0.7f alpha:1.0f]];
    button = [UIButton buttonWithType:1];
    [button setFrame:(CGRect){{80, 200}, {160, 50}}];
    [button setTitle:@"START" forState:0];
    [button addTarget:self action:@selector(start:) forControlEvents:(1U << 6)];
    [surface addSubview:button];
    [window addSubview:surface];
    [window makeKeyAndVisible];
}
- (void)start:(id)sender {
    (void)sender;
    [surface setBackgroundColor:[UIColor colorWithRed:0.1f green:0.65f blue:0.2f alpha:1.0f]];
    [button setTitle:@"DONE" forState:0];
}
@end
int main(int argc, char **argv) { return UIApplicationMain(argc, argv, 0, @"ProbeDelegate"); }
