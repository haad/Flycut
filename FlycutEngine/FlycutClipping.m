//
//  FlycutClipping.m
//  Flycut
//
//  Flycut by Gennadiy Potapov and contributors. Based on Jumpcut by Steve Cook.
//  Copyright 2011 General Arcade. All rights reserved.
//
//  This code is open-source software subject to the MIT License; see the homepage
//  at <https://github.com/TermiT/Flycut> for details.
//


#import "FlycutClipping.h"
#import <AppKit/AppKit.h>

@implementation FlycutClipping

-(id) init
{
    [self initWithContents:@""
                  withType:@""
         withDisplayLength:40
      withAppLocalizedName:@""
          withAppBundleURL:nil
             withTimestamp:0];
    return self;
}

-(id) initWithContents:(NSString *)contents withType:(NSString *)type withDisplayLength:(int)displayLength withAppLocalizedName:(NSString *)localizedName withAppBundleURL:(NSString*)bundleURL withTimestamp:(NSInteger)timestamp
{
    [super init];
    clipContents = [[[NSString alloc] init] retain];
    clipDisplayString = [[[NSString alloc] init] retain];
    clipType = [[[NSString alloc] init] retain];
    imageHash = nil;
    imageSize = NSZeroSize;

    [self setContents:contents setDisplayLength:displayLength];
    [self setType:type];
    [self setAppLocalizedName:localizedName];
    [self setAppBundleURL:bundleURL];
    [self setTimestamp:timestamp];
    [self setHasName:false];

    return self;
}

-(id) initWithImageHash:(NSString *)hash withImageSize:(NSSize)size withImageType:(NSString *)imageType withDisplayLength:(int)displayLength withAppLocalizedName:(NSString *)localizedName withAppBundleURL:(NSString*)bundleURL withTimestamp:(NSInteger)timestamp
{
    [super init];
    clipContents = [@"" retain];
    clipDisplayString = [[[NSString alloc] init] retain];
    clipType = [(imageType != nil ? imageType : NSPasteboardTypeTIFF) retain];
    clipDisplayLength = displayLength > 0 ? displayLength : 40;

    [self setImageHash:hash];
    imageSize = size;
    [self setAppLocalizedName:localizedName];
    [self setAppBundleURL:bundleURL];
    [self setTimestamp:timestamp];
    [self setHasName:false];
    [self resetDisplayString];

    return self;
}

/* - (id)initWithCoder:(NSCoder *)coder
{
    NSString * newContents;
    int newDisplayLength;
    NSString *newType;
    BOOL newHasName;
    if ( self = [super init]) {
        newContents = [NSString stringWithString:[coder decodeObject]];
        [coder decodeValueOfObjCType:@encode(int) at:&newDisplayLength];
        newType = [NSString stringWithString:[coder decodeObject]];
        [coder decodeValueOfObjCType:@encode(BOOL) at:&newHasName];
        [self 	     setContents:newContents
                setDisplayLength:newDisplayLength];
        [self setType:newType];
        [self setHasName:newHasName];
    }
    return self;
}

- (void)encodeWithCoder:(NSCoder *)coder
{
    int codeDisplayLength = [self displayLength];
    BOOL codeHasName = [self hasName];
    [coder encodeObject:[self contents]];
    [coder encodeValueOfObjCType:@encode(int) at:&codeDisplayLength];
    [coder encodeObject:[self type]];
    [coder encodeValueOfObjCType:@encode(BOOL) at:&codeHasName];
} */

-(void) setContents:(NSString *)newContents setDisplayLength:(int)newDisplayLength
{
    id old = clipContents;
    [newContents retain];
    clipContents = newContents;
    [old release];
    [clipSearchableContents release];
    clipSearchableContents = nil;
    if ( newDisplayLength  > 0 ) {
        clipDisplayLength = newDisplayLength;
    }
   [self resetDisplayString];
}

-(void) setContents:(NSString *)newContents
{
    id old = clipContents;
    [newContents retain];
    clipContents = newContents;
    [old release];
    [clipSearchableContents release];
    clipSearchableContents = nil;
    [self resetDisplayString];
}

-(void) setType:(NSString *)newType
{
    id old = clipType;
    [newType retain];
    clipType = newType;
    [old release];
}

-(void) setDisplayLength:(int)newDisplayLength
{
    if ( newDisplayLength > 0 && clipDisplayLength != newDisplayLength ) {
        clipDisplayLength = newDisplayLength;
        [self resetDisplayString];
    }
}

-(void) setAppLocalizedName:(NSString *)new
{
    id old = appLocalizedName;
    [new retain];
    appLocalizedName = new;
    [old release];
}

-(void) setAppBundleURL:(NSString *)new
{
    id old = appBundleURL;
    [new retain];
    appBundleURL = new;
    [old release];
}

-(void) setTimestamp:(NSInteger)newTimestamp
{
    clipTimestamp = newTimestamp;
}

-(void) setHasName:(BOOL)newHasName
{
        clipHasName = newHasName;
}

// Rich data is limited to non-empty RTF and HTML representations of at most 1 MiB,
// whether it was just captured or restored from a saved (possibly edited) store, so
// pasting a clipping can never replace its plain text or declare other types.
static const NSUInteger FlycutMaxRichDataLength = 1048576;

-(void) setRichData:(NSDictionary *)newRichData
{
    NSMutableDictionary *allowedRichData = nil;
    if ( [newRichData isKindOfClass:[NSDictionary class]] ) {
        for ( NSString *richType in [NSArray arrayWithObjects:NSPasteboardTypeRTF, NSPasteboardTypeHTML, nil] ) {
            id data = [newRichData objectForKey:richType];
            if ( [data isKindOfClass:[NSData class]] && [data length] > 0 && [data length] <= FlycutMaxRichDataLength ) {
                if ( nil == allowedRichData )
                    allowedRichData = [NSMutableDictionary dictionaryWithCapacity:2];
                [allowedRichData setObject:data forKey:richType];
            }
        }
    }
    id old = clipRichData;
    clipRichData = [allowedRichData copy];
    [old release];
}

-(NSDictionary *) richData
{
    return clipRichData;
}

// Where the first `characters` composed characters of text end (the whole text if it has
// no more), so a cut never splits a composed character.
static NSUInteger FlycutDisplayEnd(NSString *text, NSInteger characters)
{
    NSUInteger end = 0;
    while (end < [text length] && characters > 0) {
        end = NSMaxRange([text rangeOfComposedCharacterSequenceAtIndex:end]);
        characters--;
    }
    return end;
}

// 0 for a visible character, 1 for whitespace inside a line, 2 for a line break (LF, CR,
// NEL, U+2028, U+2029; CRLF is a CR and an LF): the same whitespace as
// +whitespaceAndNewlineCharacterSet and the line ends of -getLineStart:end:contentsEnd:forRange:.
static inline int FlycutSpaceKind(unichar c, CFCharacterSetRef spaces)
{
    if (c < 0x80)
        return (c == '\n' || c == '\r') ? 2 : ((c == ' ' || (c >= 0x09 && c <= 0x0D)) ? 1 : 0);
    if (c == 0x85 || c == 0x2028 || c == 0x2029)
        return 2;
    return CFCharacterSetIsCharacterMember(spaces, c) ? 1 : 0;
}

// The first visible character at or after `from` (NSNotFound if none), read in small pieces;
// *sawBreak tells whether a line break lies before it.
static NSUInteger FlycutNextVisible(NSString *text, NSUInteger from, NSUInteger length, BOOL *sawBreak)
{
    CFCharacterSetRef spaces = (CFCharacterSetRef)[NSCharacterSet whitespaceAndNewlineCharacterSet];
    unichar buffer[256];
    *sawBreak = NO;
    for (NSUInteger chunk = from; chunk < length; chunk += 256) {
        NSUInteger count = MIN((NSUInteger)256, length - chunk);
        [text getCharacters:buffer range:NSMakeRange(chunk, count)];
        for (NSUInteger k = 0; k < count; k++) {
            int kind = FlycutSpaceKind(buffer[k], spaces);
            if (kind == 0)
                return chunk + k;
            if (kind == 2)
                *sawBreak = YES;
        }
    }
    return NSNotFound;
}

// The whole text joined like the preview: each line break, with the whitespace around it,
// one space; whitespace at the start and end and empty lines left out. The text itself
// when it has no line break.
static NSString *FlycutAllLinesJoined(NSString *text)
{
    CFCharacterSetRef spaces = (CFCharacterSetRef)[NSCharacterSet whitespaceAndNewlineCharacterSet];
    NSUInteger length = [text length], count = 0, gap = NSNotFound;
    BOOL gapHasBreak = NO, anyBreak = NO;
    unichar *chars = malloc(MAX(length, (NSUInteger)1) * sizeof(unichar));
    if (chars == NULL)
        return text;
    [text getCharacters:chars range:NSMakeRange(0, length)];
    // Joined in place: the joined text is never longer than the text read so far.
    for (NSUInteger i = 0; i < length; i++) {
        int kind = FlycutSpaceKind(chars[i], spaces);
        if (kind != 0) {
            if (gap == NSNotFound)
                gap = i;
            if (kind == 2)
                gapHasBreak = anyBreak = YES;
            continue;
        }
        if (gap != NSNotFound && count > 0) {
            if (gapHasBreak) {
                chars[count++] = ' ';
            } else {
                memmove(chars + count, chars + gap, (i - gap) * sizeof(unichar));
                count += i - gap;
            }
        }
        gap = NSNotFound;
        gapHasBreak = NO;
        chars[count++] = chars[i];
    }
    NSString *joined = text;
    if (anyBreak) {
        // Plain ASCII is kept one byte per character, as the text itself usually is.
        BOOL ascii = YES;
        for (NSUInteger i = 0; i < count && ascii; i++)
            ascii = chars[i] < 0x80;
        if (ascii) {
            char *bytes = (char *)chars;
            for (NSUInteger i = 0; i < count; i++)
                bytes[i] = (char)chars[i];
            joined = [[[NSString alloc] initWithBytes:bytes length:count encoding:NSASCIIStringEncoding] autorelease];
        } else {
            joined = [[[NSString alloc] initWithCharacters:chars length:count] autorelease];
        }
    }
    free(chars);
    return joined;
}

-(NSString *) searchableContents
{
    if (clipSearchableContents == nil)
        clipSearchableContents = [FlycutAllLinesJoined(clipContents) retain];
    return clipSearchableContents;
}

-(void) resetDisplayString
{
    [clipDisplayString release];

    if (imageHash != nil) {
        NSString *label = [clipType isEqualToString:@"com.compuserve.gif"] ? @"GIF" : @"Image";
        NSString *newDisplayString;
        if (imageSize.width > 0 && imageSize.height > 0) {
            newDisplayString = [NSString stringWithFormat:@"[%@ %dx%d]",
                                label, (int)imageSize.width, (int)imageSize.height];
        } else {
            newDisplayString = [NSString stringWithFormat:@"[%@]", label];
        }
        [newDisplayString retain];
        clipDisplayString = newDisplayString;
        return;
    }

    // The preview is one line that shows every line of the text, so clippings that start
    // with the same line (a greeting) look different: each line break (LF, CRLF, CR, NEL,
    // U+2028, U+2029) becomes one space, and whitespace around a line and empty lines drop
    // out. The text is read in pieces of one character more than the preview shows, and
    // reading stops once the preview holds a composed character more than it shows; only
    // a run of whitespace and empty lines is passed over whole, in one pass.
    NSString *newDisplayString;
    NSCharacterSet *spaces = [NSCharacterSet whitespaceAndNewlineCharacterSet];
    NSMutableString *oneLine = [NSMutableString string];
    NSUInteger length = [clipContents length], pos = 0, displayEnd, lastJoin = NSNotFound;
    NSUInteger piece = (NSUInteger)MAX(clipDisplayLength, 0) + 1;
    BOOL full = NO;
    while (pos < length && !full) {
        BOOL lineBreak;
        NSUInteger start = FlycutNextVisible(clipContents, pos, length, &lineBreak);
        if (start == NSNotFound)
            break;
        if ([oneLine length] > 0) {
            if (lineBreak) {
                lastJoin = [oneLine length];
                [oneLine appendString:@" "];
            } else {
                // Whitespace inside a line stays; more than a piece of it cannot show.
                NSRange gap = NSMakeRange(pos, MIN(start - pos, piece));
                [oneLine appendString:[clipContents substringWithRange:gap]];
                full = FlycutDisplayEnd(oneLine, clipDisplayLength) < [oneLine length];
            }
        }
        // The visible characters from start up to the next whitespace, piece by piece; a
        // piece never ends inside a surrogate pair.
        pos = start;
        BOOL runEnds = full;
        while (!runEnds) {
            NSUInteger end = MIN(length, pos + piece);
            if (end < length && CFStringIsSurrogateHighCharacter([clipContents characterAtIndex:end - 1]))
                end++;
            NSUInteger space = [clipContents rangeOfCharacterFromSet:spaces options:0
                                                               range:NSMakeRange(pos, end - pos)].location;
            runEnds = space != NSNotFound || end == length;
            if (space != NSNotFound)
                end = space;
            [oneLine appendString:[clipContents substringWithRange:NSMakeRange(pos, end - pos)]];
            pos = end;
            full = FlycutDisplayEnd(oneLine, clipDisplayLength) < [oneLine length];
            runEnds = runEnds || full;
        }
    }
    displayEnd = FlycutDisplayEnd(oneLine, clipDisplayLength);
    if (displayEnd < [oneLine length]) {
        // A cut right after the space that joins two lines leaves that space out.
        if (lastJoin != NSNotFound && displayEnd == lastJoin + 1)
            displayEnd = lastJoin;
        newDisplayString = [[oneLine substringToIndex:displayEnd] stringByAppendingString:@"…"];
    } else {
        newDisplayString = [NSString stringWithString:oneLine];
    }
    [newDisplayString retain];
    clipDisplayString = newDisplayString;
}

-(NSString *) description
{
    NSString *description = [[super description] stringByAppendingString:@": "];
    description = [description stringByAppendingString:[self displayString]];   
    return description;
}

-(FlycutClipping *) clipping
{
    return self;
}

-(NSString *) contents
{
//    NSString *returnClipContents;
//    returnClipContents = [NSString stringWithString:clipContents];
//    return returnClipContents;
    return clipContents;
}

-(NSString *) appLocalizedName
{
    return appLocalizedName;
}

-(NSString *) appBundleURL
{
    return appBundleURL;
}

-(NSInteger) timestamp
{
    return clipTimestamp;
}

-(int) displayLength
{
    return clipDisplayLength;
}

-(NSString *) type
{
    return clipType;
}

-(NSString *) displayString
{
    // QUESTION
    // Why doesn't the below work?
    // NSString *returnClipDisplayString;
    // returnClipDisplayString = [NSString stringWithString:clipDisplayString];
    // return returnClipDisplayString;
    return clipDisplayString;
}

-(BOOL) hasName
{
    return clipHasName;
}

-(BOOL) isImageClipping
{
    return imageHash != nil;
}

-(NSString *) imageHash
{
    return imageHash;
}

-(NSSize) imageSize
{
    return imageSize;
}

-(void) setImageHash:(NSString *)hash
{
    id old = imageHash;
    [hash retain];
    imageHash = hash;
    [old release];
}

-(void) setImageSize:(NSSize)size
{
    imageSize = size;
}

- (BOOL)isEqual:(id)other {
    if (other == self)
        return YES;
    if (!other || ![other isKindOfClass:[self class]])
        return NO;
    FlycutClipping * otherClip = (FlycutClipping *)other;
    if ([self isImageClipping] && [otherClip isImageClipping])
        return [self.imageHash isEqualToString:otherClip.imageHash];
    if ([self isImageClipping] != [otherClip isImageClipping])
        return NO;
    return [self.contents isEqualToString:otherClip.contents];
}



-(void) dealloc
{
    [clipContents release];
    [clipType release];
    [appLocalizedName release];
    [appBundleURL release];
    [imageHash release];
    [clipRichData release];
    [clipSearchableContents release];
    clipDisplayLength = 0;
    [clipDisplayString release];
    clipHasName = 0;
    [super dealloc];
}
@end
