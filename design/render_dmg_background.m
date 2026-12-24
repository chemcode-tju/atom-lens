/* Render 1x (660x360) and 2x Retina (1320x720) macOS DMG background artwork
 * for Atom Lens using native macOS CoreGraphics + AppKit (SF Pro / PingFang SC).
 * Build & run:
 *   xcrun clang -fobjc-arc design/render_dmg_background.m -framework Cocoa -o /tmp/render-dmg-bg && /tmp/render-dmg-bg design
 */
#import <Cocoa/Cocoa.h>
#import <math.h>

static const CGFloat kLogicalWidth = 660.0;
static const CGFloat kLogicalHeight = 360.0;

static CGColorRef SRGB(CGFloat r, CGFloat g, CGFloat b, CGFloat a) {
    CGColorSpaceRef cs = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGFloat comps[4] = { r / 255.0, g / 255.0, b / 255.0, a };
    CGColorRef c = CGColorCreate(cs, comps);
    CGColorSpaceRelease(cs);
    return c;
}

static NSColor *NSRGB(CGFloat r, CGFloat g, CGFloat b, CGFloat a) {
    return [NSColor colorWithSRGBRed:r / 255.0 green:g / 255.0 blue:b / 255.0 alpha:a];
}

static void DrawAtomMark(CGContextRef ctx, CGPoint center, CGFloat radius, CGColorRef stroke, CGColorRef fill, CGFloat lineWidth) {
    CGContextSaveGState(ctx);
    CGContextTranslateCTM(ctx, center.x, center.y);
    CGContextSetStrokeColorWithColor(ctx, stroke);
    CGContextSetLineWidth(ctx, lineWidth);
    CGFloat rx = radius;
    CGFloat ry = radius * 0.38;
    const CGFloat angles[3] = { 0.0, 60.0, -60.0 };
    for (int i = 0; i < 3; i++) {
        CGContextSaveGState(ctx);
        CGContextRotateCTM(ctx, angles[i] * M_PI / 180.0);
        CGContextStrokeEllipseInRect(ctx, CGRectMake(-rx, -ry, rx * 2.0, ry * 2.0));
        CGContextRestoreGState(ctx);
    }
    CGContextSetFillColorWithColor(ctx, fill);
    CGFloat coreR = radius * 0.135;
    CGContextFillEllipseInRect(ctx, CGRectMake(-coreR, -coreR, coreR * 2.0, coreR * 2.0));
    CGFloat elecR = radius * 0.095;
    const CGFloat eAngles[3] = { 0.0, 120.0, 240.0 };
    for (int i = 0; i < 3; i++) {
        CGFloat rad = eAngles[i] * M_PI / 180.0;
        CGFloat ex = cos(rad) * rx;
        CGFloat ey = sin(rad) * rx;
        CGContextFillEllipseInRect(ctx, CGRectMake(ex - elecR, ey - elecR, elecR * 2.0, elecR * 2.0));
    }
    CGContextRestoreGState(ctx);
}

static void DrawCenteredText(NSString *text, CGFloat centerX, CGFloat topY, NSFont *font, NSColor *color, CGFloat kern) {
    NSMutableParagraphStyle *style = [NSMutableParagraphStyle new];
    style.alignment = NSTextAlignmentCenter;
    NSDictionary *attrs = @{
        NSFontAttributeName: font,
        NSForegroundColorAttributeName: color,
        NSParagraphStyleAttributeName: style,
        NSKernAttributeName: @(kern),
    };
    NSAttributedString *attr = [[NSAttributedString alloc] initWithString:text attributes:attrs];
    NSSize size = [attr size];
    NSRect rect = NSMakeRect(centerX - size.width / 2.0 - 6.0, topY, size.width + 12.0, size.height + 4.0);
    [attr drawInRect:rect];
}

static BOOL RenderBackground(CGFloat scale, NSString *outputPath) {
    NSInteger pxW = (NSInteger)(kLogicalWidth * scale);
    NSInteger pxH = (NSInteger)(kLogicalHeight * scale);
    NSBitmapImageRep *rep = [[NSBitmapImageRep alloc]
        initWithBitmapDataPlanes:NULL
                      pixelsWide:pxW
                      pixelsHigh:pxH
                   bitsPerSample:8
                 samplesPerPixel:4
                        hasAlpha:YES
                        isPlanar:NO
                  colorSpaceName:NSCalibratedRGBColorSpace
                     bytesPerRow:0
                    bitsPerPixel:0];
    rep.size = NSMakeSize(kLogicalWidth, kLogicalHeight);

    [NSGraphicsContext saveGraphicsState];
    NSGraphicsContext *nsCtx = [NSGraphicsContext graphicsContextWithBitmapImageRep:rep];
    [NSGraphicsContext setCurrentContext:nsCtx];
    CGContextRef ctx = nsCtx.CGContext;

    // Flip to top-left coordinate system matching macOS Finder DMG icon_locations
    CGContextTranslateCTM(ctx, 0, kLogicalHeight);
    CGContextScaleCTM(ctx, 1.0, -1.0);
    CGContextSetAllowsAntialiasing(ctx, true);
    CGContextSetShouldAntialias(ctx, true);
    CGContextSetAllowsFontSmoothing(ctx, true);
    CGContextSetShouldSmoothFonts(ctx, true);

    CGColorSpaceRef cs = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);

    // 1. Clean studio light-neutral backdrop (ensures crisp black Finder labels in both Light & Dark Mode)
    CGColorRef bg1 = SRGB(251, 252, 254, 1.0);
    CGColorRef bg2 = SRGB(244, 247, 251, 1.0);
    CGColorRef bg3 = SRGB(237, 242, 248, 1.0);
    NSArray *bgColors = @[(__bridge id)bg1, (__bridge id)bg2, (__bridge id)bg3];
    const CGFloat bgLocs[3] = { 0.0, 0.56, 1.0 };
    CGGradientRef bgGrad = CGGradientCreateWithColors(cs, (__bridge CFArrayRef)bgColors, bgLocs);
    CGContextDrawLinearGradient(ctx, bgGrad, CGPointMake(kLogicalWidth * 0.5, 0), CGPointMake(kLogicalWidth * 0.5, kLogicalHeight), 0);
    CGGradientRelease(bgGrad);
    CGColorRelease(bg1); CGColorRelease(bg2); CGColorRelease(bg3);

    // Soft top ambient highlight
    CGColorRef gl1 = SRGB(255, 255, 255, 0.96);
    CGColorRef gl2 = SRGB(255, 255, 255, 0.0);
    NSArray *glColors = @[(__bridge id)gl1, (__bridge id)gl2];
    const CGFloat glLocs[2] = { 0.0, 1.0 };
    CGGradientRef glow = CGGradientCreateWithColors(cs, (__bridge CFArrayRef)glColors, glLocs);
    CGContextDrawRadialGradient(ctx, glow, CGPointMake(kLogicalWidth * 0.5, 32), 0, CGPointMake(kLogicalWidth * 0.5, 68), 330, 0);
    CGGradientRelease(glow);
    CGColorRelease(gl1); CGColorRelease(gl2);

    // 2. Delicate orbital watermarks in opposite corners
    CGColorRef wmStroke1 = SRGB(30, 41, 59, 0.036);
    CGColorRef wmFill1 = SRGB(30, 41, 59, 0.048);
    DrawAtomMark(ctx, CGPointMake(58, 48), 124, wmStroke1, wmFill1, 1.35);
    CGColorRelease(wmStroke1); CGColorRelease(wmFill1);

    CGColorRef wmStroke2 = SRGB(37, 99, 235, 0.036);
    CGColorRef wmFill2 = SRGB(37, 99, 235, 0.048);
    DrawAtomMark(ctx, CGPointMake(kLogicalWidth - 54, kLogicalHeight - 38), 138, wmStroke2, wmFill2, 1.35);
    CGColorRelease(wmStroke2); CGColorRelease(wmFill2);

    // 3. Header brand lockup (Atom mark + "Atom Lens")
    NSFont *titleFont = [NSFont systemFontOfSize:22.0 weight:NSFontWeightSemibold];
    NSDictionary *titleAttrs = @{
        NSFontAttributeName: titleFont,
        NSForegroundColorAttributeName: NSRGB(24, 28, 36, 1.0),
        NSKernAttributeName: @(-0.35),
    };
    NSAttributedString *titleAttr = [[NSAttributedString alloc] initWithString:@"Atom Lens" attributes:titleAttrs];
    NSSize titleSize = [titleAttr size];
    CGFloat markDiameter = 25.0;
    CGFloat lockupGap = 9.0;
    CGFloat lockupWidth = markDiameter + lockupGap + titleSize.width;
    CGFloat lockupX = (kLogicalWidth - lockupWidth) / 2.0;
    CGFloat headerCenterY = 50.0;

    CGColorRef markStroke = SRGB(71, 85, 105, 0.92);
    CGColorRef markFill = SRGB(24, 28, 36, 1.0);
    DrawAtomMark(ctx, CGPointMake(lockupX + markDiameter / 2.0, headerCenterY), 12.0, markStroke, markFill, 1.25);
    CGColorRelease(markStroke); CGColorRelease(markFill);

    NSGraphicsContext *flipped = [NSGraphicsContext graphicsContextWithCGContext:ctx flipped:YES];
    [NSGraphicsContext setCurrentContext:flipped];

    [titleAttr drawAtPoint:NSMakePoint(lockupX + markDiameter + lockupGap, headerCenterY - titleSize.height / 2.0 - 0.5)];

    NSFont *subtitleFont = [NSFont systemFontOfSize:12.5 weight:NSFontWeightRegular];
    DrawCenteredText(@"拖动应用图标到右侧「应用程序」完成安装 · Drag to Applications to install",
                     kLogicalWidth / 2.0, 75.0, subtitleFont, NSRGB(90, 103, 122, 1.0), 0.0);

    // 4. Soft diffuse radial halos behind left & right icon landing zones
    // Calibrated for default macOS Finder (no Tab Bar / Path Bar): Iloc (176, 234) & (484, 234)
    // renders icon visual centers at y=214, strictly aligned with arrowY=214.
    CGFloat arrowY = 214.0;
    CGFloat leftX = 176.0, rightX = 484.0, centerX = kLogicalWidth / 2.0;

    CGColorRef lh1 = SRGB(255, 255, 255, 0.92);
    CGColorRef lh2 = SRGB(255, 255, 255, 0.0);
    NSArray *lhColors = @[(__bridge id)lh1, (__bridge id)lh2];
    CGGradientRef leftHalo = CGGradientCreateWithColors(cs, (__bridge CFArrayRef)lhColors, glLocs);
    CGContextDrawRadialGradient(ctx, leftHalo, CGPointMake(leftX, arrowY + 8.0), 0, CGPointMake(leftX, arrowY + 8.0), 118, 0);
    CGGradientRelease(leftHalo);
    CGColorRelease(lh1); CGColorRelease(lh2);

    CGColorRef rh1 = SRGB(226, 239, 255, 0.65);
    CGColorRef rh2 = SRGB(226, 239, 255, 0.0);
    NSArray *rhColors = @[(__bridge id)rh1, (__bridge id)rh2];
    CGGradientRef rightHalo = CGGradientCreateWithColors(cs, (__bridge CFArrayRef)rhColors, glLocs);
    CGContextDrawRadialGradient(ctx, rightHalo, CGPointMake(rightX, arrowY + 8.0), 0, CGPointMake(rightX, arrowY + 8.0), 118, 0);
    CGGradientRelease(rightHalo);
    CGColorRelease(rh1); CGColorRelease(rh2);

    // 5. Center designer directional arrow (centered at x=330, y=214)
    CGContextSaveGState(ctx);
    CGColorRef railColor = SRGB(100, 116, 139, 0.28);
    CGContextSetStrokeColorWithColor(ctx, railColor);
    CGContextSetLineWidth(ctx, 1.5);
    CGContextSetLineCap(ctx, kCGLineCapRound);
    const CGFloat dotDash[2] = { 1.5, 6.5 };
    CGContextSetLineDash(ctx, 0, dotDash, 2);
    CGContextMoveToPoint(ctx, leftX + 76.0, arrowY);
    CGContextAddLineToPoint(ctx, rightX - 76.0, arrowY);
    CGContextStrokePath(ctx);
    CGColorRelease(railColor);
    CGContextRestoreGState(ctx);

    CGFloat pillW = 80.0, pillH = 46.0;
    CGRect pillRect = CGRectMake(centerX - pillW / 2.0, arrowY - pillH / 2.0, pillW, pillH);

    CGContextSaveGState(ctx);
    CGColorRef pillShadow = SRGB(37, 99, 235, 0.16);
    CGContextSetShadowWithColor(ctx, CGSizeMake(0, -6), 16, pillShadow);
    CGColorRef pillFill = SRGB(255, 255, 255, 0.99);
    CGContextSetFillColorWithColor(ctx, pillFill);
    CGPathRef pillPath = CGPathCreateWithRoundedRect(pillRect, pillH / 2.0, pillH / 2.0, NULL);
    CGContextAddPath(ctx, pillPath);
    CGContextFillPath(ctx);
    CGPathRelease(pillPath);
    CGColorRelease(pillFill);
    CGColorRelease(pillShadow);
    CGContextRestoreGState(ctx);

    CGContextSaveGState(ctx);
    CGColorRef pillBorder = SRGB(59, 130, 246, 0.24);
    CGContextSetStrokeColorWithColor(ctx, pillBorder);
    CGContextSetLineWidth(ctx, 1.0);
    CGPathRef pillBorderPath = CGPathCreateWithRoundedRect(CGRectInset(pillRect, 0.5, 0.5), pillH / 2.0 - 0.5, pillH / 2.0 - 0.5, NULL);
    CGContextAddPath(ctx, pillBorderPath);
    CGContextStrokePath(ctx);
    CGPathRelease(pillBorderPath);
    CGColorRelease(pillBorder);
    CGContextRestoreGState(ctx);

    // Leading motion chevron + bold gradient arrow
    CGContextSaveGState(ctx);
    CGContextSetLineCap(ctx, kCGLineCapRound);
    CGContextSetLineJoin(ctx, kCGLineJoinRound);
    CGColorRef trailColor = SRGB(59, 130, 246, 0.30);
    CGContextSetStrokeColorWithColor(ctx, trailColor);
    CGContextSetLineWidth(ctx, 2.2);
    CGContextMoveToPoint(ctx, centerX - 19.5, arrowY - 5.5);
    CGContextAddLineToPoint(ctx, centerX - 14.0, arrowY);
    CGContextAddLineToPoint(ctx, centerX - 19.5, arrowY + 5.5);
    CGContextStrokePath(ctx);
    CGColorRelease(trailColor);

    CGMutablePathRef arrowPath = CGPathCreateMutable();
    CGPathMoveToPoint(arrowPath, NULL, centerX - 7.5, arrowY);
    CGPathAddLineToPoint(arrowPath, NULL, centerX + 16.5, arrowY);
    CGPathMoveToPoint(arrowPath, NULL, centerX + 8.5, arrowY - 8.0);
    CGPathAddLineToPoint(arrowPath, NULL, centerX + 17.5, arrowY);
    CGPathAddLineToPoint(arrowPath, NULL, centerX + 8.5, arrowY + 8.0);

    CGPathRef stroked = CGPathCreateCopyByStrokingPath(arrowPath, NULL, 3.1, kCGLineCapRound, kCGLineJoinRound, 4.0);
    CGContextAddPath(ctx, stroked);
    CGContextClip(ctx);
    CGColorRef ar1 = SRGB(59, 130, 246, 1.0);
    CGColorRef ar2 = SRGB(37, 99, 235, 1.0);
    CGColorRef ar3 = SRGB(29, 78, 216, 1.0);
    NSArray *arColors = @[(__bridge id)ar1, (__bridge id)ar2, (__bridge id)ar3];
    const CGFloat arLocs[3] = { 0.0, 0.55, 1.0 };
    CGGradientRef arrowGrad = CGGradientCreateWithColors(cs, (__bridge CFArrayRef)arColors, arLocs);
    CGContextDrawLinearGradient(ctx, arrowGrad, CGPointMake(centerX - 10, arrowY), CGPointMake(centerX + 20, arrowY), 0);
    CGGradientRelease(arrowGrad);
    CGColorRelease(ar1); CGColorRelease(ar2); CGColorRelease(ar3);
    CGPathRelease(stroked);
    CGPathRelease(arrowPath);
    CGContextRestoreGState(ctx);

    CGColorSpaceRelease(cs);
    [NSGraphicsContext restoreGraphicsState];

    NSData *png = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
    return [png writeToFile:outputPath atomically:YES];
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        NSString *dir = argc > 1 ? [NSString stringWithUTF8String:argv[1]] : @".";
        NSString *out1x = [dir stringByAppendingPathComponent:@"dmg-background.png"];
        NSString *out2x = [dir stringByAppendingPathComponent:@"dmg-background@2x.png"];
        if (!RenderBackground(1.0, out1x) || !RenderBackground(2.0, out2x)) {
            fprintf(stderr, "Failed to render DMG background images.\n");
            return 1;
        }
        printf("Rendered:\n  %s\n  %s\n", out1x.UTF8String, out2x.UTF8String);
    }
    return 0;
}
