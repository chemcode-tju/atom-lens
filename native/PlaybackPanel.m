#import "PlaybackPanel.h"

extern NSString *AtomLensText(NSString *zh, NSString *en);

// The deployment target also supports macOS 12. Resolve the public AppKit class
// at runtime so builds using a pre-26 SDK retain the WebKit fallback.
@protocol AtomLensGlassMaterial
@property (strong) NSView *contentView;
@property CGFloat cornerRadius;
@property (strong) NSColor *tintColor;
@end

// Keep AppKit's pop-up menu, keyboard navigation and accessibility. Only the
// closed button uses the same rounded text-field bezel as the numeric rows.
@interface AtomLensSpeedCell : NSPopUpButtonCell
@end

@implementation AtomLensSpeedCell
- (void)drawWithFrame:(NSRect)frame inView:(NSView *)view {
    CGFloat x = NSMaxX(frame)-15, y = NSMidY(frame);
    CGFloat dy = view.isFlipped ? 2 : -2;
    NSBezierPath *arrow = [NSBezierPath bezierPath];
    arrow.lineWidth = 1.5;
    arrow.lineCapStyle = NSLineCapStyleRound;
    arrow.lineJoinStyle = NSLineJoinStyleRound;
    [arrow moveToPoint:NSMakePoint(x-4, y-dy)];
    [arrow lineToPoint:NSMakePoint(x, y+dy)];
    [arrow lineToPoint:NSMakePoint(x+4, y-dy)];
    [NSColor.secondaryLabelColor setStroke];
    [arrow stroke];
}
@end

static NSRect playbackFieldRect(CGFloat y) { return NSMakeRect(165, y, 104, 25); }

@interface AtomLensPlaybackPanel ()
@property (weak) WKWebView *web;
@property (weak) NSTextField *speedValue;
@property NSNumber *token;
@property NSDictionary *settings;
@end

@implementation AtomLensPlaybackPanel
+ (BOOL)isAvailable {
    Class glass = NSClassFromString(@"NSGlassEffectView");
    return [glass instancesRespondToSelector:@selector(setContentView:)] &&
           [glass instancesRespondToSelector:@selector(setCornerRadius:)] &&
           [glass instancesRespondToSelector:@selector(setTintColor:)];
}

+ (NSPopover *)showForWebView:(WKWebView *)web settings:(NSDictionary *)settings {
    if (![self isAvailable] || ![settings[@"token"] isKindOfClass:NSNumber.class]) return nil;
    AtomLensPlaybackPanel *panel = [self new];
    panel.web = web;
    panel.token = settings[@"token"];
    panel.settings = settings;
    NSPopover *popover = [NSPopover new];
    popover.behavior = NSPopoverBehaviorTransient;
    if (@available(macOS 14.0, *)) popover.hasFullSizeContent = YES;
    BOOL dark = [settings[@"dark"] boolValue];
    popover.appearance = [NSAppearance appearanceNamed:dark ? NSAppearanceNameDarkAqua : NSAppearanceNameAqua];
    popover.contentViewController = panel;
    popover.delegate = panel;
    // The bridge reports CSS pixels from the top-left of the whole web view.
    CGFloat x = [settings[@"x"] doubleValue], y = [settings[@"y"] doubleValue];
    NSRect anchor = NSMakeRect(NSMinX(web.frame)+x-12, NSMaxY(web.frame)-y-24, 24, 24);
    [popover showRelativeToRect:anchor ofView:web.superview preferredEdge:NSMaxYEdge];
    return popover.isShown ? popover : nil;
}

- (void)loadView {
    NSRect frame = NSMakeRect(0, 0, 288, 206);
    NSView<AtomLensGlassMaterial> *glass = [[NSClassFromString(@"NSGlassEffectView") alloc] initWithFrame:frame];
    // Let the system popover clip the glass and its arrow as a single surface.
    glass.cornerRadius = 0;
    glass.tintColor = [self.settings[@"dark"] boolValue] ? [NSColor colorWithWhite:0.13 alpha:0.38]
                                                       : [NSColor colorWithWhite:1.0 alpha:0.30];
    NSView *backing = [[NSView alloc] initWithFrame:frame];
    glass.contentView = backing;
    self.view = glass;
    NSView *content = [[NSView alloc] initWithFrame:frame];
    content.translatesAutoresizingMaskIntoConstraints = NO;
    [backing addSubview:content];
    [NSLayoutConstraint activateConstraints:@[
        [content.widthAnchor constraintEqualToConstant:NSWidth(frame)],
        [content.heightAnchor constraintEqualToConstant:NSHeight(frame)],
        [content.centerXAnchor constraintEqualToAnchor:glass.safeAreaLayoutGuide.centerXAnchor],
        [content.centerYAnchor constraintEqualToAnchor:glass.safeAreaLayoutGuide.centerYAnchor],
    ]];

    NSArray *titles = @[AtomLensText(@"播放设置", @"Playback settings"), AtomLensText(@"播放速度", @"Playback speed"),
                        AtomLensText(@"每秒帧数", @"Frames per second"), AtomLensText(@"每隔 N 帧播放", @"Frame step"),
                        AtomLensText(@"循环播放", @"Loop")];
    for (NSInteger i=0; i<titles.count; i++) {
        NSTextField *label = [NSTextField labelWithString:titles[i]];
        label.frame = NSMakeRect(18, 171-38*i, 180, 20);
        if (i==0) label.font = [NSFont systemFontOfSize:13 weight:NSFontWeightSemibold];
        [content addSubview:label];
    }

    NSPopUpButton *speed = [[NSPopUpButton alloc] initWithFrame:playbackFieldRect(132) pullsDown:NO];
    speed.cell = [[AtomLensSpeedCell alloc] initTextCell:@"" pullsDown:NO];
    speed.font = [NSFont systemFontOfSize:13];
    for (NSString *factor in self.settings[@"factors"]) {
        [speed addItemWithTitle:[factor stringByAppendingString:@"×"]];
        speed.lastItem.representedObject = factor;
        if ([factor isEqual:self.settings[@"speed"]]) [speed selectItem:speed.lastItem];
    }
    // The pop-up owns interaction. Its readout shares the exact inset and
    // appearance of the editable fields without a second accessibility stop.
    NSTextField *readout = [NSTextField textFieldWithString:speed.titleOfSelectedItem ?: @""];
    readout.frame = speed.frame;
    readout.bezelStyle = NSTextFieldRoundedBezel;
    readout.font = speed.font;
    readout.editable = NO;
    readout.selectable = NO;
    readout.accessibilityElement = NO;
    [content addSubview:readout];
    self.speedValue = readout;
    speed.target = self;
    speed.action = @selector(changeSpeed:);
    [speed setAccessibilityLabel:titles[1]];
    [content addSubview:speed];
    [self addInteger:@"fps" title:titles[2] limit:120 y:94 to:content];
    [self addInteger:@"step" title:titles[3] limit:10000 y:56 to:content];

    NSSwitch *loop = [NSSwitch new];
    loop.frame = NSMakeRect(228, 15, 42, 26);
    loop.state = [self.settings[@"loop"] boolValue] ? NSControlStateValueOn : NSControlStateValueOff;
    loop.target = self;
    loop.action = @selector(changeLoop:);
    [loop setAccessibilityLabel:titles[4]];
    [content addSubview:loop];
}

- (void)viewDidAppear {
    [super viewDidAppear];
    // A mouse click should not open with a keyboard focus ring on the first field.
    if (NSApp.currentEvent.type != NSEventTypeKeyDown) [self.view.window makeFirstResponder:nil];
}

- (void)addInteger:(NSString *)field title:(NSString *)title limit:(NSInteger)limit y:(CGFloat)y to:(NSView *)content {
    NSTextField *input = [NSTextField textFieldWithString:@""];
    input.frame = playbackFieldRect(y);
    input.font = [NSFont systemFontOfSize:13];
    input.bezelStyle = NSTextFieldRoundedBezel;
    NSNumberFormatter *format = [NSNumberFormatter new];
    format.minimum = @1;
    format.maximum = @(limit);
    format.allowsFloats = NO;
    input.formatter = format;
    input.integerValue = [self.settings[field] integerValue];
    input.identifier = field;
    input.target = self;
    input.action = @selector(changeNumber:);
    input.cell.sendsActionOnEndEditing = YES;
    [input setAccessibilityLabel:title];
    [content addSubview:input];
}

- (void)changeNumber:(NSTextField *)sender {
    NSNumberFormatter *format = sender.formatter;
    if (sender.integerValue >= format.minimum.integerValue && sender.integerValue <= format.maximum.integerValue)
        [self update:sender.identifier value:@(sender.integerValue)];
}
- (void)changeLoop:(NSSwitch *)sender { [self update:@"loop" value:@(sender.state==NSControlStateValueOn)]; }
- (void)changeSpeed:(NSPopUpButton *)sender {
    self.speedValue.stringValue = sender.titleOfSelectedItem;
    [self update:@"speed" value:sender.selectedItem.representedObject];
}
- (void)popoverDidClose:(NSNotification *)notification { [self update:@"closed" value:@YES]; }
- (void)update:(NSString *)field value:(id)value {
    [self.web callAsyncJavaScript:@"window.atomLensPlaybackChange(token, field, value)"
                       arguments:@{@"token":self.token, @"field":field, @"value":value}
                         inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:nil];
}
@end
