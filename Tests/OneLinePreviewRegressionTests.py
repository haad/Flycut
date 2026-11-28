#!/usr/bin/env python3
"""The one-line preview of a text clipping shows all of its lines.

The preview (the menu-bar list's rows, the search window's rows and the VoiceOver
labels made from them) used to show only the first line, so clippings that start
with the same line, such as a greeting ("Hallo,"), looked alike. Now each line
break (LF, CRLF as one, CR, NEL, U+2028, U+2029) becomes one space, whitespace
around a line and empty lines drop out, and the result is cut after the display
length in composed characters as before; a cut right after the space that joins
two lines leaves that space out. Images keep their labels; the clipping itself
keeps its lines (the bezel shows the whole text). Building the preview reads a
long line only as far as the preview needs.

Searching (the menu-bar list's filter and the search window go through
FlycutStore's -previousIndexes:containing:, its sister
-previousDisplayStrings:containing: matches alike) finds what a row shows: a
search that runs across a joined line break matches, in the whole text and not
only in the preview; a search still matches the text itself.

The fixture compiles the real FlycutClipping, FlycutStore and FlycutOperator
sources with FixtureIsolation.h (defaults in memory); the image store is an
in-memory stand-in and the autosave export aborts. It prints one JSON object,
case name -> preview, and the tests compare whole strings.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "Tests" / "Fixtures"

FIXTURE = r"""
#import <Cocoa/Cocoa.h>
#import "FixtureIsolation.h"
// No real Application Support lookup: the autosave path is never taken, and a lookup
// would get the temporary directory.
static NSArray *FCPreviewSearchPath(NSSearchPathDirectory d, NSSearchPathDomainMask m, BOOL e) {
    (void)d; (void)m; (void)e;
    return @[NSTemporaryDirectory()];
}
#define NSSearchPathForDirectoriesInDomains FCPreviewSearchPath
#define DLog(...) do {} while (0)
#include "FlycutEngine/FlycutClipping.m"
#include "FlycutEngine/FlycutStore.m"
#include "FlycutOperator.m"
#undef NSSearchPathForDirectoriesInDomains

@implementation FlycutImageStore
+ (FlycutImageStore *)sharedStore {
    static FlycutImageStore *shared = nil;
    if (shared == nil) shared = [FlycutImageStore alloc];   // never -init: no directory
    return shared;
}
+ (NSString *)fileExtensionForType:(NSString *)uti { return @"png"; }
- (void)deleteImageForHash:(NSString *)hash {}
- (void)persistMemoryOnlyImageForHash:(NSString *)hash {}
- (NSData *)imageDataForHash:(NSString *)hash { return nil; }
- (BOOL)hasImageForHash:(NSString *)hash { return YES; }
@end

@interface FCPreviewOperator : FlycutOperator
@end
@implementation FCPreviewOperator
- (bool)saveFromStore:(FlycutStore *)store atIndex:(int)index withPrefix:(NSString *)prefix {
    fprintf(stderr, "FAIL: the fixture reached the autosave export\n");
    abort();
}
@end

// A text that records how far it was read: the end of the furthest character asked for.
@interface FCReadCountingString : NSString {
    NSString *backing;
    NSUInteger readTo;
}
- (instancetype)initWithText:(NSString *)text;
- (NSUInteger)readTo;
@end
@implementation FCReadCountingString
- (instancetype)initWithText:(NSString *)text { if ((self = [super init])) backing = [text copy]; return self; }
- (void)dealloc { [backing release]; [super dealloc]; }
- (NSUInteger)length { return [backing length]; }
- (unichar)characterAtIndex:(NSUInteger)index { readTo = MAX(readTo, index + 1); return [backing characterAtIndex:index]; }
- (void)getCharacters:(unichar *)buffer range:(NSRange)range {
    readTo = MAX(readTo, NSMaxRange(range));
    [backing getCharacters:buffer range:range];
}
- (NSUInteger)readTo { return readTo; }
@end

static NSString *Repeat(NSString *unit, NSUInteger count) {
    NSMutableString *s = [NSMutableString stringWithCapacity:[unit length] * count];
    for (NSUInteger i = 0; i < count; i++) [s appendString:unit];
    return s;
}

// The rows a search finds, through both of FlycutStore's search methods: the indexes
// (newest first) and the display strings.
static NSDictionary *Search(FlycutStore *store, NSString *query) {
    return @{@"indexes": [store previousIndexes:40 containing:query],
             @"displayStrings": [store previousDisplayStrings:40 containing:query]};
}

static FlycutClipping *Text(NSString *text, int length) {
    return [[[FlycutClipping alloc] initWithContents:text withType:NSPasteboardTypeString withDisplayLength:length
                                withAppLocalizedName:@"Fixture" withAppBundleURL:nil withTimestamp:0] autorelease];
}

int main(void) {
    @autoreleasepool {
        NSMutableDictionary *out = [NSMutableDictionary dictionary];
        NSDictionary *texts = @{
            @"lf": @"Hallo,\nwie geht es dir?",
            @"crlf": @"Hallo,\r\nwie geht es dir?",
            @"cr": @"Hallo,\rwie geht es dir?",
            @"line-separator": @"Hallo,\u2028wie geht es dir?",
            @"paragraph-separator": @"Hallo,\u2029wie geht es dir?",
            @"empty-lines": @"Hallo,\n\n\r\n\r\rwie geht es dir?",
            @"blank-lines": @"Hallo,\n \t \n\u00a0\nwie geht es dir?",
            @"leading-and-trailing-lines": @"\n\n  Hallo,  \n\n",
            @"whitespace-around-lines": @"  Hallo,\t \n\t wie geht es dir?  \n",
            @"whitespace-inside-lines": @"Hallo,  Anna\nwie\tgeht  es?",
            @"only-whitespace": @" \n\t\r\n ",
            @"greeting-anna": @"Hallo,\n\nAnna, das Treffen ist morgen.",
            @"greeting-bernd": @"Hallo,\r\n\r\nBernd, die Rechnung ist da.",
            @"single-line": @"Einkaufsliste: Milch, Brot",
        };
        for (NSString *name in texts) out[name] = [Text(texts[name], 40) displayString];
        // NEL (U+0085) is a control character, which a C string literal may not name.
        out[@"nel"] = [Text([NSString stringWithFormat:@"Hallo,%Cwie geht es dir?", (unichar)0x0085], 40) displayString];
        out[@"cut-after-join"] = [Text(@"Hallo,\nwie geht es dir? Lange nicht gesehen.", 20) displayString];
        out[@"exact-length-then-more"] = [Text(@"Hallo Anna\nBis dann", 10) displayString];
        out[@"exact-length-then-empty"] = [Text(@"Hallo Anna\n\n \n", 10) displayString];
        out[@"composed-across-join"] = [Text(@"e\u0301\n\U0001F469\u200D\U0001F4BBX", 3) displayString];
        // Changed contents and display length build the preview again.
        FlycutClipping *changed = Text(@"erste Fassung", 40);
        [changed setContents:@"Hallo,\nAnna"];
        out[@"set-contents"] = [changed displayString];
        FlycutClipping *shorter = Text(@"Hallo,\nAnna und Bernd", 40);
        [shorter setDisplayLength:9];
        out[@"set-display-length"] = [shorter displayString];
        // The clipping keeps its lines: the bezel shows its contents.
        out[@"contents-of-greeting-anna"] = [Text(texts[@"greeting-anna"], 40) contents];
        // Images keep their labels.
        FlycutClipping *image = [[[FlycutClipping alloc] initWithImageHash:@"hash" withImageSize:NSMakeSize(1280, 720)
            withImageType:NSPasteboardTypePNG withDisplayLength:40 withAppLocalizedName:@"Fixture" withAppBundleURL:nil withTimestamp:0] autorelease];
        out[@"image"] = [image displayString];
        // Clippings loaded from the saved store.
        FCPreviewOperator *op = [[[FCPreviewOperator alloc] init] autorelease];
        FlycutStore *restored = [[[FlycutStore alloc] initRemembering:40 displaying:10 withDisplayLength:40] autorelease];
        NSDictionary *saved = @{@"jcList": @[
            @{@"Contents": @"Hallo,\r\n\r\nAnna, das Treffen ist morgen.", @"Type": NSPasteboardTypeString, @"Timestamp": @2},
            @{@"ImageHash": @"hash", @"ImageWidth": @1280, @"ImageHeight": @720, @"Type": NSPasteboardTypePNG, @"Timestamp": @1}]};
        [op loadEngineFrom:saved key:@"jcList" into:restored];
        out[@"stored-text"] = [restored clippingDisplayStringAtPosition:0] ?: @"(none)";
        out[@"stored-image"] = [restored clippingDisplayStringAtPosition:1] ?: @"(none)";
        // A cut right after the space that joins two lines leaves that space out; a space
        // inside a line at the cut stays, as before.
        out[@"cut-after-joining-space"] = [Text(@"Dear Sir,\r\n\r\nthank you.", 10) displayString];
        out[@"cut-after-space-inside-a-line"] = [Text(@"Dear Sir, thank you.", 10) displayString];
        // A long line is read only as far as the preview needs (here 4 MB without a space,
        // such as encoded data), also after empty lines.
        NSString *longLine = Repeat(@"x", 4 * 1024 * 1024);
        FCReadCountingString *counted = [[[FCReadCountingString alloc] initWithText:longLine] autorelease];
        FlycutClipping *longClipping = Text(counted, 40);
        out[@"long-line-read-to"] = @([counted readTo]);
        out[@"long-line"] = [longClipping displayString];
        FCReadCountingString *countedAfterLines = [[[FCReadCountingString alloc]
            initWithText:[@"\n\n  \r\n" stringByAppendingString:longLine]] autorelease];
        (void)Text(countedAfterLines, 40);
        out[@"long-line-after-empty-lines-read-to"] = @([countedAfterLines readTo]);
        // Read in pieces, a composed character is still never split: here a piece ends
        // inside the skin tone that belongs to the third character.
        out[@"piece-end-inside-a-composed-character"] = [Text(@"e\u0301\u0301\u0301b\U0001F44D\U0001F3FBx", 3) displayString];
        // Search: what a row shows is found, also across a joined line break, in the whole
        // text; the text itself still matches.
        FlycutStore *searched = [[[FlycutStore alloc] initRemembering:40 displaying:10 withDisplayLength:40] autorelease];
        NSArray *searchTexts = @[
            @"Hallo  \n  Bernd",
            @"Sehr geehrte Damen und Herren,\r\n\r\nvielen Dank f\u00fcr Ihre Nachricht.\r\nMit freundlichen\r\n  Gr\u00fc\u00dfen\r\nAnna",
            @"Hallo,\nMax\n\nDanke",
        ];
        for (NSString *text in searchTexts)
            [searched addClipping:text ofType:NSPasteboardTypeString fromAppLocalizedName:@"Fixture"
                fromAppBundleURL:nil atTimestamp:0 withRichData:nil];
        NSMutableDictionary *searches = [NSMutableDictionary dictionary];
        for (NSString *query in @[@"Max Danke", @"hallo, max", @"Danke", @"freundlichen Gr\u00fc\u00dfen",
                                  @"Hallo  ", @"  Bernd", @"Max\n\nDanke", @"Bernd Max", @"Herren, vielen"])
            searches[query] = Search(searched, query);
        out[@"search"] = searches;
        // Changed contents (through both setters): the search follows them.
        [[searched clippingAtPosition:0] setContents:@"Hallo,\nAnna\n\nDanke"];
        [[searched clippingAtPosition:1] setContents:@"Mit freundlichen\r\nWorten, Bernd" setDisplayLength:40];
        NSMutableDictionary *afterChange = [NSMutableDictionary dictionary];
        for (NSString *query in @[@"Max Danke", @"Anna Danke", @"freundlichen Gr\u00fc\u00dfen", @"freundlichen Worten"])
            afterChange[query] = Search(searched, query);
        out[@"search-after-change"] = afterChange;
        // Every row's preview (without its ellipsis) finds its row, through both methods.
        NSMutableArray *previewMisses = [NSMutableArray array];
        for (NSString *name in texts) {
            FlycutStore *one = [[[FlycutStore alloc] initRemembering:40 displaying:10 withDisplayLength:40] autorelease];
            [one addClipping:texts[name] ofType:NSPasteboardTypeString fromAppLocalizedName:@"Fixture"
                fromAppBundleURL:nil atTimestamp:0 withRichData:nil];
            NSString *shown = [one clippingDisplayStringAtPosition:0];
            if ([shown hasSuffix:@"\u2026"]) shown = [shown substringToIndex:[shown length] - 1];
            if ([shown length] == 0) continue;
            NSDictionary *found = Search(one, shown);
            if ([found[@"indexes"] count] != 1) [previewMisses addObject:[name stringByAppendingString:@" (indexes)"]];
            if ([found[@"displayStrings"] count] != 1) [previewMisses addObject:[name stringByAppendingString:@" (display strings)"]];
        }
        [previewMisses sortUsingSelector:@selector(compare:)];
        out[@"preview-search-misses"] = previewMisses;
        NSData *json = [NSJSONSerialization dataWithJSONObject:out options:NSJSONWritingSortedKeys error:NULL];
        fwrite([json bytes], 1, [json length], stdout);
        fputc('\n', stdout);
    }
    return 0;
}
"""

JOINED = "Hallo, wie geht es dir?"


class OneLinePreviewRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory(prefix="flycut-one-line-preview-")
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.artifacts = pathlib.Path(os.environ.get("FLYCUT_TEST_ARTIFACTS") or cls.temporary.name)
        cls.artifacts.mkdir(parents=True, exist_ok=True)
        source = cls.artifacts / "OneLinePreviewFixture.m"
        source.write_text(FIXTURE, encoding="utf-8")
        cls.binary = cls.artifacts / "OneLinePreviewFixture"
        command = ["/usr/bin/xcrun", "clang", "-fno-objc-arc", "-fobjc-weak", "-fblocks", "-fmodules",
                   "-mmacosx-version-min=13.5", "-arch", "arm64",
                   "-I", str(ROOT), "-I", str(ROOT / "FlycutEngine"), "-I", str(FIXTURES),
                   str(source), "-framework", "Cocoa", "-o", str(cls.binary)]
        build = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, timeout=240)
        (cls.artifacts / "build.log").write_text(build.stdout + build.stderr)
        if build.returncode:
            raise AssertionError(f"fixture compile failed ({build.returncode}):\n{build.stderr}")
        run = subprocess.run([str(cls.binary)], cwd=ROOT, capture_output=True, timeout=60)
        (cls.artifacts / "previews.json").write_bytes(run.stdout)
        if run.returncode:
            raise AssertionError(f"fixture failed ({run.returncode}):\n{run.stderr.decode(errors='replace')}")
        cls.previews = json.loads(run.stdout.decode("utf-8"))

    def assertPreviews(self, expected: dict[str, str]) -> None:
        for name, preview in expected.items():
            self.assertEqual(self.previews[name], preview, name)

    def test_each_kind_of_line_break_becomes_one_space(self) -> None:
        self.assertPreviews({name: JOINED for name in
                             ("lf", "crlf", "cr", "nel", "line-separator", "paragraph-separator")})

    def test_empty_and_blank_lines_drop_out(self) -> None:
        self.assertPreviews({"empty-lines": JOINED, "blank-lines": JOINED,
                             "leading-and-trailing-lines": "Hallo,", "only-whitespace": ""})

    def test_whitespace_around_each_line_drops_and_inside_a_line_stays(self) -> None:
        self.assertPreviews({"whitespace-around-lines": JOINED,
                             "whitespace-inside-lines": "Hallo,  Anna wie\tgeht  es?"})

    def test_clippings_that_start_with_the_same_line_look_different(self) -> None:
        self.assertPreviews({"greeting-anna": "Hallo, Anna, das Treffen ist morgen.",
                             "greeting-bernd": "Hallo, Bernd, die Rechnung ist da."})

    def test_the_joined_text_is_cut_after_the_display_length_in_composed_characters(self) -> None:
        self.assertPreviews({"cut-after-join": "Hallo, wie geht es d\u2026",
                             "exact-length-then-more": "Hallo Anna\u2026",
                             "exact-length-then-empty": "Hallo Anna",
                             "composed-across-join": "e\u0301 \U0001F469\u200D\U0001F4BB\u2026"})

    def test_changed_contents_and_display_length_build_the_preview_again(self) -> None:
        self.assertPreviews({"set-contents": "Hallo, Anna", "set-display-length": "Hallo, An\u2026"})

    def test_clippings_loaded_from_the_saved_store_show_all_lines(self) -> None:
        self.assertPreviews({"stored-text": "Hallo, Anna, das Treffen ist morgen.",
                             "stored-image": "[Image 1280x720]"})

    def test_single_lines_and_images_look_as_before_and_the_clipping_keeps_its_lines(self) -> None:
        self.assertPreviews({"single-line": "Einkaufsliste: Milch, Brot", "image": "[Image 1280x720]",
                             "contents-of-greeting-anna": "Hallo,\n\nAnna, das Treffen ist morgen."})

    def test_a_cut_right_after_a_joining_space_leaves_the_space_out(self) -> None:
        self.assertPreviews({"cut-after-joining-space": "Dear Sir,\u2026",
                             "cut-after-space-inside-a-line": "Dear Sir, \u2026"})

    def test_a_long_line_is_read_only_as_far_as_the_preview_needs(self) -> None:
        self.assertEqual(self.previews["long-line"], "x" * 40 + "\u2026")
        self.assertLessEqual(self.previews["long-line-read-to"], 1024)
        self.assertLessEqual(self.previews["long-line-after-empty-lines-read-to"], 1024)

    def test_reading_in_pieces_never_splits_a_composed_character(self) -> None:
        self.assertEqual(self.previews["piece-end-inside-a-composed-character"],
                         "e\u0301\u0301\u0301b\U0001F44D\U0001F3FB\u2026")

    def assertSearch(self, query: str, rows: list[str], key: str = "search") -> None:
        # The fixture adds three texts; the newest (index 0) is the greeting to Max.
        names = {0: "Hallo, Max Danke", 1: "Sehr geehrte Damen und Herren, vielen Da\u2026",
                 2: "Hallo Bernd"}
        if key == "search-after-change":
            names[0], names[1] = "Hallo, Anna Danke", "Mit freundlichen Worten, Bernd"
        found = self.previews[key][query]
        self.assertEqual([names[i] for i in found["indexes"]], rows, f"{query!r}: -previousIndexes:containing:")
        self.assertEqual(found["displayStrings"], rows, f"{query!r}: -previousDisplayStrings:containing:")

    def test_search_finds_text_a_row_shows_across_a_line_break(self) -> None:
        self.assertSearch("Max Danke", ["Hallo, Max Danke"])
        self.assertSearch("hallo, max", ["Hallo, Max Danke"])
        self.assertSearch("Herren, vielen", ["Sehr geehrte Damen und Herren, vielen Da\u2026"])
        self.assertSearch("Bernd Max", [])

    def test_search_across_a_line_break_covers_the_whole_text(self) -> None:
        self.assertSearch("freundlichen Gr\u00fc\u00dfen", ["Sehr geehrte Damen und Herren, vielen Da\u2026"])

    def test_search_still_matches_the_text_itself(self) -> None:
        self.assertSearch("Danke", ["Hallo, Max Danke"])
        self.assertSearch("Hallo  ", ["Hallo Bernd"])
        self.assertSearch("  Bernd", ["Hallo Bernd"])
        self.assertSearch("Max\n\nDanke", ["Hallo, Max Danke"])

    def test_search_follows_changed_contents(self) -> None:
        self.assertSearch("Max Danke", [], key="search-after-change")
        self.assertSearch("Anna Danke", ["Hallo, Anna Danke"], key="search-after-change")
        self.assertSearch("freundlichen Gr\u00fc\u00dfen", [], key="search-after-change")
        self.assertSearch("freundlichen Worten", ["Mit freundlichen Worten, Bernd"], key="search-after-change")

    def test_every_row_preview_finds_its_row(self) -> None:
        self.assertEqual(self.previews["preview-search-misses"], [])

    def test_the_fixture_reaches_no_real_lookup_or_input(self) -> None:
        symbols = subprocess.check_output(["/usr/bin/nm", "-u", str(self.binary)], text=True)
        for symbol in ("_NSSearchPathForDirectoriesInDomains", "_CGEventPost"):
            self.assertNotIn(symbol, symbols.split())


if __name__ == "__main__":
    unittest.main()
