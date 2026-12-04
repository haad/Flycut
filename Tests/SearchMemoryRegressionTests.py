#!/usr/bin/env python3
"""A search does not keep the clippings it looked at.

FlycutStore's two searches, -previousIndexes:containing: (the menu-bar list's filter
and the search window) and -previousDisplayStrings:containing:, walk a copy of the
history. The copy is released when the search is done, so a search leaves no reference
to any clipping behind: once a clipping is no longer referenced by the store, it is
freed as it is without a search, and with it the joined text a spaced search built for
it.

The fixture compiles the real FlycutClipping, FlycutStore and FlycutOperator sources with
FixtureIsolation.h (defaults in memory); the image store is an in-memory stand-in and
the autosave export aborts. Each case reads every clipping's retain count (manual
reference counting, autorelease pools drained) before and after its searches and prints
one JSON object, case name -> both lists.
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
static NSArray *FCSearchMemorySearchPath(NSSearchPathDirectory d, NSSearchPathDomainMask m, BOOL e) {
    (void)d; (void)m; (void)e;
    return @[NSTemporaryDirectory()];
}
#define NSSearchPathForDirectoriesInDomains FCSearchMemorySearchPath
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

@interface FCSearchMemoryOperator : FlycutOperator
@end
@implementation FCSearchMemoryOperator
- (bool)saveFromStore:(FlycutStore *)store atIndex:(int)index withPrefix:(NSString *)prefix {
    fprintf(stderr, "FAIL: the fixture reached the autosave export\n");
    abort();
}
@end

static NSArray *Texts(void) {
    return @[@"Hallo,\nMax\n\nDanke", @"Sehr geehrte Damen\r\nund Herren", @"eine Zeile", @"Zeile eins\nZeile zwei",
             @"Gruss\nAnna"];
}

// Every clipping's retain count, read in a pool of its own.
static NSArray *RetainCounts(FlycutStore *store) {
    NSMutableArray *counts = [NSMutableArray array];
    @autoreleasepool {
        for (int i = 0; i < [store jcListCount]; i++) [counts addObject:@([[store clippingAtPosition:i] retainCount])];
    }
    return counts;
}

// A store with the texts, then the given searches (each in its own pool, as a run-loop turn
// drains it): the retain counts before and after.
static NSDictionary *AroundSearches(NSArray *searches, int howMany) {
    NSDictionary *result = nil;
    @autoreleasepool {
        FlycutStore *store = [[FlycutStore alloc] initRemembering:40 displaying:10 withDisplayLength:40];
        @autoreleasepool {
            for (NSString *text in Texts())
                [store addClipping:text ofType:NSPasteboardTypeString fromAppLocalizedName:@"Fixture"
                    fromAppBundleURL:nil atTimestamp:0 withRichData:nil];
        }
        NSArray *before = RetainCounts(store);
        for (NSArray *search in searches) {
            @autoreleasepool {
                NSString *query = [search[1] length] ? search[1] : nil;
                if ([search[0] isEqual:@"indexes"]) [store previousIndexes:howMany containing:query];
                else [store previousDisplayStrings:howMany containing:query];
            }
        }
        result = [@{@"before": before, @"after": RetainCounts(store)} retain];
        [store release];
    }
    return [result autorelease];
}

int main(void) {
    @autoreleasepool {
        NSMutableDictionary *out = [NSMutableDictionary dictionary];
        // No search: both methods without a search text list the newest clippings.
        out[@"no-search"] = AroundSearches(@[@[@"indexes", @""], @[@"strings", @""]], 40);
        // A word search, a spaced search (builds the joined text) and one that matches nothing.
        out[@"indexes"] = AroundSearches(@[@[@"indexes", @"Zeile"], @[@"indexes", @"Max Danke"], @[@"indexes", @"nirgends"]], 40);
        out[@"display-strings"] = AroundSearches(@[@[@"strings", @"Zeile"], @[@"strings", @"Max Danke"],
                                                   @[@"strings", @"nirgends"]], 40);
        // A search that stops at its first hit.
        out[@"indexes-first-hit"] = AroundSearches(@[@[@"indexes", @"e"]], 1);
        out[@"display-strings-first-hit"] = AroundSearches(@[@[@"strings", @"e"]], 1);
        NSData *json = [NSJSONSerialization dataWithJSONObject:out options:NSJSONWritingSortedKeys error:NULL];
        fwrite([json bytes], 1, [json length], stdout);
        fputc('\n', stdout);
    }
    return 0;
}
"""


class SearchMemoryRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory(prefix="flycut-search-memory-")
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.artifacts = pathlib.Path(os.environ.get("FLYCUT_TEST_ARTIFACTS") or cls.temporary.name)
        cls.artifacts.mkdir(parents=True, exist_ok=True)
        source = cls.artifacts / "SearchMemoryFixture.m"
        source.write_text(FIXTURE, encoding="utf-8")
        cls.binary = cls.artifacts / "SearchMemoryFixture"
        command = ["/usr/bin/xcrun", "clang", "-fno-objc-arc", "-fobjc-weak", "-fblocks", "-fmodules",
                   "-mmacosx-version-min=13.5", "-arch", "arm64",
                   "-I", str(ROOT), "-I", str(ROOT / "FlycutEngine"), "-I", str(FIXTURES),
                   str(source), "-framework", "Cocoa", "-o", str(cls.binary)]
        build = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, timeout=240)
        (cls.artifacts / "build.log").write_text(build.stdout + build.stderr)
        if build.returncode:
            raise AssertionError(f"fixture compile failed ({build.returncode}):\n{build.stderr}")
        run = subprocess.run([str(cls.binary)], cwd=ROOT, capture_output=True, timeout=60)
        (cls.artifacts / "retain-counts.json").write_bytes(run.stdout)
        if run.returncode:
            raise AssertionError(f"fixture failed ({run.returncode}):\n{run.stderr.decode(errors='replace')}")
        cls.counts = json.loads(run.stdout.decode("utf-8"))

    def assertNothingKept(self, case: str) -> None:
        counts = self.counts[case]
        self.assertEqual(len(counts["before"]), 5, case)
        self.assertEqual(counts["after"], counts["before"], f"{case}: retain counts after the searches")

    # The fixture's own measure: listing without a search keeps nothing.
    def test_listing_without_a_search_keeps_no_clipping(self) -> None:
        self.assertNothingKept("no-search")

    def test_the_list_and_search_window_search_keeps_no_clipping(self) -> None:
        self.assertNothingKept("indexes")
        self.assertNothingKept("indexes-first-hit")

    def test_the_display_string_search_keeps_no_clipping(self) -> None:
        self.assertNothingKept("display-strings")
        self.assertNothingKept("display-strings-first-hit")

    def test_the_fixture_reaches_no_real_lookup_or_input(self) -> None:
        symbols = subprocess.check_output(["/usr/bin/nm", "-u", str(self.binary)], text=True)
        for symbol in ("_NSSearchPathForDirectoriesInDomains", "_CGEventPost"):
            self.assertNotIn(symbol, symbols.split())


if __name__ == "__main__":
    unittest.main()
