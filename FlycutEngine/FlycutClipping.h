//
//  FlycutClipping.h
//  Flycut
//
//  Flycut by Gennadiy Potapov and contributors. Based on Jumpcut by Steve Cook.
//  Copyright 2011 General Arcade. All rights reserved.
//
//  This code is open-source software subject to the MIT License; see the homepage
//  at <https://github.com/TermiT/Flycut> for details.
//

#import <Foundation/Foundation.h>

@interface FlycutClipping : NSObject {
    NSString * clipContents;
    NSString * clipType;
    int clipDisplayLength;
    NSString * clipDisplayString;
    BOOL clipHasName;
    NSString * appLocalizedName;
    NSString * appBundleURL;
    NSInteger clipTimestamp;
    NSString * imageHash;
    NSSize imageSize;
    // Optional rich representations of the text (pasteboard type -> NSData), e.g. RTF or HTML
    NSDictionary * clipRichData;
    // The text joined into one line for searching (-searchableContents); built on first use,
    // dropped when the contents change, never saved.
    NSString * clipSearchableContents;
}

-(id) initWithContents:(NSString *)contents withType:(NSString *)type withDisplayLength:(int)displayLength withAppLocalizedName:(NSString *)localizedName withAppBundleURL:(NSString *)bundleURL withTimestamp:(NSInteger)timestamp;
-(id) initWithImageHash:(NSString *)hash withImageSize:(NSSize)size withImageType:(NSString *)imageType withDisplayLength:(int)displayLength withAppLocalizedName:(NSString *)localizedName withAppBundleURL:(NSString *)bundleURL withTimestamp:(NSInteger)timestamp;
/* -(id) initWithCoder:(NSCoder *)coder;
-(void) decodeWithCoder:(NSCoder *)coder; */
-(NSString *) description;

// set values
-(void) setContents:(NSString *)newContents setDisplayLength:(int)newDisplayLength;
-(void) setContents:(NSString *)newContents;
-(void) setType:(NSString *)newType;
-(void) setDisplayLength:(int)newDisplayLength;
-(void) setHasName:(BOOL)newHasName;
-(void) setRichData:(NSDictionary *)newRichData;

// Retrieve values
-(FlycutClipping *) clipping;
-(NSString *) contents;
-(int) displayLength;
-(NSString *) displayString;
-(NSString *) type;
-(NSString *) appLocalizedName;
-(NSString *) appBundleURL;
-(NSInteger) timestamp;
-(BOOL) hasName;
-(BOOL) isImageClipping;
-(NSString *) imageHash;
-(NSSize) imageSize;
-(void) setImageHash:(NSString *)hash;
-(void) setImageSize:(NSSize)size;
-(NSDictionary *) richData;
// The whole text as one line, joined like the preview (each line break with the whitespace
// around it one space, empty lines left out), so a search finds text that a row shows across
// a line break. The text itself when it has no line break. Built on the first call and
// kept until the contents change, without a lock: call it on the main thread only, as the
// stores' searches do.
-(NSString *) searchableContents;

// Additional functions
-(void) resetDisplayString;

@end
