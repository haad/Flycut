#!/usr/bin/env python3
"""Regression tests for "Paste as plain text" giving way to the app in front.

When one of the frontmost app's menu commands uses the plain-text hotkey's keys (Apple's
"Paste and Match Style" on Option-Shift-Command-V in TextEdit, Mail, Notes and Safari, the
Finder's "Paste Item Exactly"), Flycut releases the hotkey while that app is in front and no
editable text has its keyboard focus, so the app's own command runs; it takes the hotkey back
when an app without such a command comes forward, and while text in that app has the focus
(the Finder's rename field, where Paste Item Exactly would put the clipboard into the folder as
a new file), or while the clipboard holds plain text alone: then the app's own paste variant has
nothing to remove, and Microsoft Word's "Paste and Match Formatting" refuses such a clipboard with
the alert sound. The existing clipboard poll decides that once per clipboard change, from the
types alone. Flycut follows that app's focus with an AXObserver and asks the focused element,
off the main thread, for its subrole, then whether its value can be set and only then for its
role: a browser may switch on its accessibility support when asked for the role of its page
view. A password field is ruled out by its subrole first; a focus it cannot follow or read
leaves the keys to the app. Of the application element only the focused element is asked.
Flycut learns this by reading the app's menu bar through the Accessibility API, key-equivalent
attributes only (FlycutMenuShortcuts.h), on each activation, off the main thread, within a
time budget, cached per process, and only while the hotkey can be registered at all. A failed or
cut-short read keeps Flycut's hotkey, unless an earlier complete read of the same process found
the app's command; one in which the app did not answer a request in time is begun again a few
times while the app stays in front. A read under way stops when another app comes forward, and
nothing more is read of an app in front that quit. The hotkey's key is matched by what it types with Command in the current
keyboard layout. Without Accessibility Flycut neither reads menus nor takes the hotkey.

The policy fixture compiles FlycutMenuShortcuts.h alone; its scanner runs over a fake menu tree
whose reader records every attribute asked for, and whose items carry titles that must never
be asked for. Its time budget runs on a virtual clock that each fake read moves on; the AX
reader's two calls are redirected to fakes by compile flags. The app fixture links the production AppController with the shared paste test
environment: the workspace notification centre, the menu read and the Accessibility check are
stand-ins, and SGHotKeyCenter registers nothing. Its clipboard is an in-memory board of real
NSPasteboardItems that counts each request for its generation, each listing of its types or items
and every content read. Its AXObserver and focus reads are redirected
by compile flags to fakes that answer from a table of focused elements and record every
attribute asked for; a fake notification is delivered only while the observer's run loop
source is in the main run loop. The keyboard layout calls are redirected by
compile flags to a fake that hands out an installed layout, for this process only; the Mac's
input source is never changed.

The AX encodings used below are the ones the menus of TextEdit, Finder, Terminal and Firefox
report (read-only scan, key equivalents only): AXMenuItemCmdModifiers 0 = Command, 1 = Shift,
2 = Option, 4 = Control, 8 = no Command; AXMenuItemCmdChar is upper case.
"""
import pathlib
import re
import subprocess
import tempfile
import unittest
from PasteNativeTestSupport import build_fixture, run_fixture

ROOT = pathlib.Path(__file__).resolve().parents[1]
ALLOWED_ATTRIBUTES = {'kAXMenuBarAttribute', 'kAXChildrenAttribute', 'kAXMenuItemCmdCharAttribute',
                      'kAXMenuItemCmdVirtualKeyAttribute', 'kAXMenuItemCmdModifiersAttribute'}
# What following the keyboard focus may name: the focused element, its role and subrole, and
# its value only to ask whether it can be set.
FOCUS_ATTRIBUTES = {'kAXFocusedUIElementAttribute', 'kAXRoleAttribute', 'kAXSubroleAttribute', 'kAXValueAttribute'}
# The app fixture's Accessibility calls for the focus, redirected to its fakes.
AX_REDIRECTS = {'AXObserverCreate': 'FCTestAXObserverCreate', 'AXObserverAddNotification': 'FCTestAXObserverAddNotification',
                'AXObserverRemoveNotification': 'FCTestAXObserverRemoveNotification',
                'AXObserverGetRunLoopSource': 'FCTestAXObserverGetRunLoopSource',
                'AXUIElementCopyMultipleAttributeValues': 'FCTestAXCopyMultipleAttributeValues',
                'AXUIElementIsAttributeSettable': 'FCTestAXIsAttributeSettable',
                'AXUIElementSetMessagingTimeout': 'FCTestAXSetMessagingTimeout'}
TITLE = 'FCMenuTitleMarker-51d2'
# Both fixtures write this line, with the mode, only when the mode returned 0 (see their main()).
DONE = 'FCYieldFixtureDone'

POLICY_FIXTURE = r'''
#import <AppKit/AppKit.h>
#import <objc/runtime.h>
#import "FlycutMenuShortcuts.h"

static const NSUInteger Cmd = NSEventModifierFlagCommand, Shift = NSEventModifierFlagShift,
    Opt = NSEventModifierFlagOption, Ctrl = NSEventModifierFlagControl;
static const NSUInteger OptShiftCmd = NSEventModifierFlagOption | NSEventModifierFlagShift | NSEventModifierFlagCommand;

// One menu item's key equivalent as AX reports it: character, virtual key, modifiers.
static NSArray *Item(id c, id k, id m) { return @[c ?: [NSNull null], k ?: [NSNull null], m ?: [NSNull null]]; }
static NSArray *V(NSInteger m) { return Item(@"V", nil, @(m)); }

static int Match(NSArray *item, NSUInteger flags, BOOL expected, int code)
{
    if (FlycutMenuShortcutIsHotkey(item, 9, @"v", flags) != expected) {
        fprintf(stderr, "%s against flags 0x%lx: expected %d\n", [[item description] UTF8String], (unsigned long)flags, expected);
        return code;
    }
    return 0;
}

// The key equivalents on V of each app's menus (other keys left out; they never match).
static NSDictionary *Apps(void)
{
    return @{
        // Paste, Paste and Match Style, Paste Style, Paste Ruler
        @"TextEdit": @[V(0), V(3), V(2), V(4), Item(@"S", nil, @0)],
        // Paste, Move Item Here, Paste Item Exactly
        @"Finder": @[V(0), V(2), V(3)],
        // Paste, Paste as Quotation, Paste and Match Style
        @"Mail": @[V(0), V(1), V(3)],
        @"Notes": @[V(0), V(3)],
        @"Safari": @[V(0), V(3)],
        // Paste, Paste Escaped Text, Paste Selection, Paste Selection Escaped
        @"Terminal": @[V(0), V(4), V(1), V(5)],
        @"Firefox": @[V(0)],
        // VS Code's menus: Paste only (its Markdown preview is a keybinding, not a menu item)
        @"Code": @[V(0), Item(@"P", nil, @1)],
    };
}

// A fake menu tree. Every node has a title the scanner must never ask for.
@interface Node : NSObject
@property(retain) NSArray *children;
@property(retain) NSArray *shortcut;
@end
@implementation Node
@end

static Node *Tree(NSUInteger menus, NSUInteger itemsPerMenu, NSArray *special, NSUInteger specialMenu)
{
    Node *bar = [[Node new] autorelease];
    NSMutableArray *barItems = [NSMutableArray array];
    for (NSUInteger m = 0; m < menus; m++) {
        Node *barItem = [[Node new] autorelease], *menu = [[Node new] autorelease];
        NSMutableArray *items = [NSMutableArray array];
        for (NSUInteger i = 0; i < itemsPerMenu; i++) {
            Node *item = [[Node new] autorelease];
            item.shortcut = Item(@"K", nil, @0);
            [items addObject:item];
        }
        // The special items come first in their menu.
        if (m == specialMenu) for (NSArray *s in special) { Node *item = [[Node new] autorelease]; item.shortcut = s; [items insertObject:item atIndex:0]; }
        menu.children = items;
        barItem.children = @[menu];
        [barItems addObject:barItem];
    }
    bar.children = barItems;
    Node *app = [[Node new] autorelease];
    app.children = @[bar];  // reached only through AXMenuBar
    return app;
}

static NSMutableSet *asked;
static double delayPerElement;
// The scan measures its budget with -[NSProcessInfo systemUptime]. The fixture answers it
// from a clock that only the fake reads move, so the budget cases give the same result on a
// busy machine: real sleeps there took so long that the budget ran out before the first menu.
static NSTimeInterval virtualUptime = 1000.0;
static NSTimeInterval VirtualUptime(id self, SEL cmd) { (void)self; (void)cmd; return virtualUptime; }
static BOOL failMenuBar;
static BOOL lateMenuBar;      // the menu bar request runs into the timeout
static NSUInteger lateRead;   // that request (counted from 1) runs into the timeout
static NSUInteger reads;

static NSArray *FakeRead(id element, NSArray *attributes, BOOL *timedOut)
{
    reads++;
    *timedOut = NO;
    if (reads == lateRead) { *timedOut = YES; return nil; }
    [asked addObjectsFromArray:attributes];
    virtualUptime += delayPerElement;  // a slow element read, on the scan's clock
    Node *node = element;
    NSMutableArray *values = [NSMutableArray array];
    for (NSString *attribute in attributes) {
        id value = [NSNull null];
        if ([attribute isEqual:(NSString *)kAXMenuBarAttribute]) {
            if (failMenuBar) return nil;
            if (lateMenuBar) { *timedOut = YES; return nil; }
            value = [node.children firstObject] ?: [NSNull null];
        } else if ([attribute isEqual:(NSString *)kAXChildrenAttribute]) {
            value = node.shortcut == nil ? (node.children ?: @[]) : [NSNull null];
        } else if ([attribute isEqual:(NSString *)kAXMenuItemCmdCharAttribute]) {
            value = node.shortcut ? node.shortcut[0] : [NSNull null];
        } else if ([attribute isEqual:(NSString *)kAXMenuItemCmdVirtualKeyAttribute]) {
            value = node.shortcut ? node.shortcut[1] : [NSNull null];
        } else if ([attribute isEqual:(NSString *)kAXMenuItemCmdModifiersAttribute]) {
            value = node.shortcut ? node.shortcut[2] : [NSNull null];
        } else if ([attribute isEqual:@"AXTitle"]) {
            value = @"FCMenuTitleMarker-51d2";
        }
        [values addObject:value];
    }
    return values;
}

// FlycutAXReadMenuValues' two AX calls, redirected here by compile flags.
static float lastTimeout = -1;
static CFArrayRef answer;
static AXError answerError = kAXErrorSuccess;
AXError FCTestSetMessagingTimeout(AXUIElementRef element, float timeout) { (void)element; lastTimeout = timeout; return kAXErrorSuccess; }
AXError FCTestCopyMultipleAttributeValues(AXUIElementRef element, CFArrayRef attributes, AXCopyMultipleAttributeOptions options,
                                          CFArrayRef *values)
{
    (void)element; (void)attributes; (void)options;
    if (answerError != kAXErrorSuccess) return answerError;
    *values = (CFArrayRef)CFRetain(answer);
    return kAXErrorSuccess;
}

static BOOL Yields(NSDictionary *scan, NSUInteger flags)
{
    return FlycutPlainPasteYieldsToApp(NO, [scan[@"read"] boolValue] ? scan[@"shortcuts"] : nil, 9, @"v", flags);
}

static int RunPolicy(int argc, const char **argv);

// As in the main fixture: only a mode that returned 0 writes the last line the tests require.
int main(int argc, const char **argv)
{
    int status = RunPolicy(argc, argv);
    if (status == 0) fprintf(stderr, "FCYieldFixtureDone %s\n", argv[1]);
    return status;
}

static int RunPolicy(int argc, const char **argv)
{
    @autoreleasepool {
        if (argc < 2) return 2;
        NSString *mode = [NSString stringWithUTF8String:argv[1]];
        method_setImplementation(class_getInstanceMethod(object_getClass([NSProcessInfo processInfo]), @selector(systemUptime)), (IMP)VirtualUptime);
        if ([[NSProcessInfo processInfo] systemUptime] != virtualUptime) return 3;
        asked = [[NSMutableSet set] retain];
        FlycutMenuValuesReader reader = ^NSArray *(id element, NSArray *attributes, BOOL *timedOut) { return FakeRead(element, attributes, timedOut); };
        if ([mode isEqualToString:@"modifiers"]) {
            if (FlycutCocoaFlagsForAXMenuModifiers(0) != Cmd) return 10;
            if (FlycutCocoaFlagsForAXMenuModifiers(kAXMenuItemModifierShift) != (Cmd | Shift)) return 11;
            if (FlycutCocoaFlagsForAXMenuModifiers(kAXMenuItemModifierOption) != (Cmd | Opt)) return 12;
            if (FlycutCocoaFlagsForAXMenuModifiers(kAXMenuItemModifierControl) != (Cmd | Ctrl)) return 13;
            if (FlycutCocoaFlagsForAXMenuModifiers(kAXMenuItemModifierShift | kAXMenuItemModifierOption) != OptShiftCmd) return 14;
            if (FlycutCocoaFlagsForAXMenuModifiers(kAXMenuItemModifierNoCommand) != 0) return 15;
            if (FlycutCocoaFlagsForAXMenuModifiers(kAXMenuItemModifierNoCommand | kAXMenuItemModifierShift | kAXMenuItemModifierOption) != (Shift | Opt)) return 16;
            return 0;
        }
        if ([mode isEqualToString:@"encodings"]) {
            int r;
            if ((r = Match(V(3), OptShiftCmd, YES, 20))) return r;
            if ((r = Match(Item(@"v", nil, @3), OptShiftCmd, YES, 21))) return r;   // the character's case does not matter
            if ((r = Match(V(0), OptShiftCmd, NO, 22))) return r;                    // Paste
            if ((r = Match(V(1), OptShiftCmd, NO, 23))) return r;                    // Shift-Command-V
            if ((r = Match(V(1), Shift | Cmd, YES, 24))) return r;
            if ((r = Match(V(2), OptShiftCmd, NO, 25))) return r;
            if ((r = Match(V(7), OptShiftCmd, NO, 26))) return r;                    // Control too
            if ((r = Match(V(8 | 3), OptShiftCmd, NO, 27))) return r;                // no Command
            if ((r = Match(V(8 | 3), Opt | Shift, YES, 28))) return r;
            if ((r = Match(Item(@"V", nil, nil), Cmd, YES, 29))) return r;           // no modifiers attribute: Command alone
            if ((r = Match(Item(nil, @9, @3), OptShiftCmd, YES, 30))) return r;      // a virtual key instead of a character
            if ((r = Match(Item(nil, @8, @3), OptShiftCmd, NO, 31))) return r;
            if ((r = Match(Item(@"B", nil, @3), OptShiftCmd, NO, 32))) return r;
            if ((r = Match(Item(@"", nil, @3), OptShiftCmd, NO, 33))) return r;
            if ((r = Match(Item(nil, nil, @3), OptShiftCmd, NO, 34))) return r;
            if ((r = Match(V(3), OptShiftCmd | NSEventModifierFlagFunction, YES, 35))) return r;  // only the four modifiers count
            if (FlycutMenuShortcutIsHotkey(V(3), -1, nil, 0)) return 36;            // an empty hotkey matches nothing
            if (FlycutMenuShortcutIsHotkey(V(3), 9, nil, OptShiftCmd)) return 37;    // no character for the key: no match by character
            if (!FlycutMenuShortcutIsHotkey(Item(@"V", @9, @3), 9, nil, OptShiftCmd)) return 38;
            if (FlycutMenuShortcutIsHotkey(@[@"V"], 9, @"v", OptShiftCmd)) return 39; // malformed entry
            return 0;
        }
        if ([mode isEqualToString:@"apps"]) {
            NSDictionary *apps = Apps();
            NSSet *keep = [NSSet setWithObjects:@"TextEdit", @"Finder", @"Mail", @"Notes", @"Safari", nil];
            for (NSString *app in apps) {
                BOOL yields = FlycutPlainPasteYieldsToApp(NO, apps[app], 9, @"v", OptShiftCmd);
                if (yields != [keep containsObject:app]) { fprintf(stderr, "%s: yields %d\n", [app UTF8String], yields); return 40; }
            }
            // On Shift-Command-V Flycut would give way to Terminal's Paste Selection and Mail's quote.
            for (NSString *app in apps) {
                BOOL yields = FlycutPlainPasteYieldsToApp(NO, apps[app], 9, @"v", Shift | Cmd);
                if (yields != ([app isEqual:@"Terminal"] || [app isEqual:@"Mail"])) { fprintf(stderr, "%s on shift: %d\n", [app UTF8String], yields); return 41; }
            }
            return 0;
        }
        if ([mode isEqualToString:@"decision"]) {
            NSArray *textEdit = Apps()[@"TextEdit"];
            if (!FlycutPlainPasteYieldsToApp(NO, textEdit, 9, @"v", OptShiftCmd)) return 50;
            if (FlycutPlainPasteYieldsToApp(YES, textEdit, 9, @"v", OptShiftCmd)) return 51;  // Flycut in front
            if (FlycutPlainPasteYieldsToApp(NO, nil, 9, @"v", OptShiftCmd)) return 52;        // menus not read
            if (FlycutPlainPasteYieldsToApp(NO, @[], 9, @"v", OptShiftCmd)) return 53;
            if (FlycutPlainPasteYieldsToApp(NO, textEdit, -1, nil, 0)) return 54;
            return 0;
        }
        if ([mode isEqualToString:@"scan"]) {
            Node *app = Tree(8, 20, @[V(3)], 2);
            NSDictionary *scan = FlycutScanMenuShortcuts(app, reader, 5.0, 4000, nil);
            if (![scan[@"read"] boolValue] || ![scan[@"complete"] boolValue]) return 60;
            // menu bar + 8 bar items + 8 menus + 161 items
            if ([scan[@"elements"] unsignedIntegerValue] != 1 + 8 + 8 + 161) { fprintf(stderr, "elements %s\n", [[scan[@"elements"] description] UTF8String]); return 61; }
            if ([scan[@"shortcuts"] count] != 161) return 62;
            if (!Yields(scan, OptShiftCmd) || Yields(scan, Shift | Cmd)) return 63;
            if (![scan[@"seconds"] isKindOfClass:[NSNumber class]]) return 64;
            return 0;
        }
        if ([mode isEqualToString:@"attributes"]) {
            FlycutScanMenuShortcuts(Tree(3, 5, @[V(3)], 1), reader, 5.0, 4000, nil);
            NSSet *allowed = [NSSet setWithObjects:(NSString *)kAXMenuBarAttribute, (NSString *)kAXChildrenAttribute,
                              (NSString *)kAXMenuItemCmdCharAttribute, (NSString *)kAXMenuItemCmdVirtualKeyAttribute,
                              (NSString *)kAXMenuItemCmdModifiersAttribute, nil];
            if (![asked isSubsetOfSet:allowed]) { fprintf(stderr, "asked for %s\n", [[asked description] UTF8String]); return 70; }
            if (![[NSSet setWithArray:FlycutMenuScanAttributes()] isSubsetOfSet:allowed] || [FlycutMenuScanAttributes() count] != 4) return 71;
            // One read per element: the scan asks for all of an element's attributes at once.
            if (reads != 1 + 1 + 3 + 3 + 16) { fprintf(stderr, "%lu reads\n", (unsigned long)reads); return 72; }
            return 0;
        }
        if ([mode isEqualToString:@"budget"]) {
            delayPerElement = 0.005;
            Node *app = Tree(10, 30, @[V(3)], 9);  // the match is in the last menu
            double start = [[NSProcessInfo processInfo] systemUptime];
            NSDictionary *scan = FlycutScanMenuShortcuts(app, reader, 0.1, 4000, nil);
            double took = [[NSProcessInfo processInfo] systemUptime] - start;
            if (![scan[@"read"] boolValue] || [scan[@"complete"] boolValue]) return 80;
            if (took > 0.1 + 0.05) { fprintf(stderr, "took %.3f s\n", took); return 81; }
            if ([scan[@"elements"] unsignedIntegerValue] >= 300) return 82;
            // Cut short before the match: Flycut keeps its hotkey.
            if (Yields(scan, OptShiftCmd)) return 83;
            return 0;
        }
        if ([mode isEqualToString:@"budget-after-match"]) {
            delayPerElement = 0.005;
            Node *app = Tree(10, 30, @[V(3)], 0);  // the match is in the first menu
            NSDictionary *scan = FlycutScanMenuShortcuts(app, reader, 0.1, 4000, nil);
            if ([scan[@"complete"] boolValue]) return 85;
            // What was read before the budget ran out counts: the app has the command.
            if (!Yields(scan, OptShiftCmd)) return 86;
            return 0;
        }
        if ([mode isEqualToString:@"limit"]) {
            NSDictionary *scan = FlycutScanMenuShortcuts(Tree(20, 300, @[V(3)], 19), reader, 30.0, 1000, nil);
            if ([scan[@"complete"] boolValue] || [scan[@"elements"] unsignedIntegerValue] != 1000) return 90;
            if (Yields(scan, OptShiftCmd)) return 91;
            return 0;
        }
        if ([mode isEqualToString:@"ax-reader"]) {
            // A missing attribute comes back as an AXValue wrapping its error: NSNull. Other
            // values pass as they are, the copied array is released, a failed request is nil.
            AXError noValue = kAXErrorNoValue;
            CGPoint point = CGPointZero;
            AXValueRef missing = AXValueCreate(kAXValueTypeAXError, &noValue), other = AXValueCreate(kAXValueTypeCGPoint, &point);
            NSArray *values = @[(id)missing, @"V", @3, (id)other];
            answer = (CFArrayRef)values;
            CFIndex before = CFGetRetainCount(answer);
            BOOL late = YES;
            NSArray *read = FlycutAXReadMenuValues(@"element", FlycutMenuScanAttributes(), &late);
            if (lastTimeout != FlycutMenuScanMessagingTimeout) return 100;
            if ([read count] != 4 || read[0] != [NSNull null] || ![read[1] isEqual:@"V"] || ![read[2] isEqual:@3] ||
                read[3] != (id)other) { fprintf(stderr, "read %s\n", [[read description] UTF8String]); return 101; }
            if (CFGetRetainCount(answer) != before) return 102;
            answerError = kAXErrorCannotComplete;
            if (late) return 104;
            if (FlycutAXReadMenuValues(@"element", FlycutMenuScanAttributes(), &late) != nil) return 103;
            // kAXErrorCannotComplete: the request ran into the messaging timeout. Other errors do not.
            if (!late) return 105;
            answerError = kAXErrorFailure;
            if (FlycutAXReadMenuValues(@"element", FlycutMenuScanAttributes(), &late) != nil || late) return 106;
            answerError = kAXErrorInvalidUIElement;
            if (FlycutAXReadMenuValues(@"element", FlycutMenuScanAttributes(), &late) != nil || late) return 107;
            CFRelease(missing);
            CFRelease(other);
            return 0;
        }
        if ([mode isEqualToString:@"timed-out"]) {
            // Whether a request of the read ran into the timeout: only then can a new read find more.
            NSDictionary *scan = FlycutScanMenuShortcuts(Tree(3, 5, @[V(3)], 1), reader, 5.0, 4000, nil);
            if (![scan[@"complete"] boolValue] || ![scan[@"timedOut"] isEqual:@NO]) return 110;
            // The app answers at once that it has no menu bar (the login window).
            NSDictionary *none = FlycutScanMenuShortcuts([[Node new] autorelease], reader, 5.0, 4000, nil);
            if ([none[@"read"] boolValue] || ![none[@"timedOut"] isEqual:@NO]) return 111;
            // The menu bar request fails for another reason.
            failMenuBar = YES;
            NSDictionary *failed = FlycutScanMenuShortcuts(Tree(3, 3, @[V(3)], 0), reader, 5.0, 4000, nil);
            if ([failed[@"read"] boolValue] || ![failed[@"timedOut"] isEqual:@NO]) return 112;
            failMenuBar = NO;
            // The menu bar request runs into the timeout.
            lateMenuBar = YES;
            NSDictionary *late = FlycutScanMenuShortcuts(Tree(3, 3, @[V(3)], 0), reader, 5.0, 4000, nil);
            if ([late[@"read"] boolValue] || ![late[@"timedOut"] boolValue]) return 113;
            lateMenuBar = NO;
            // An element's request runs into it: the walk goes on past that element and says so.
            reads = 0;
            lateRead = 3;
            NSDictionary *gap = FlycutScanMenuShortcuts(Tree(3, 5, @[V(3)], 1), reader, 5.0, 4000, nil);
            if (![gap[@"read"] boolValue] || ![gap[@"timedOut"] boolValue] || reads < 10) return 114;
            lateRead = 0;
            // Cut short by the element limit or by the time budget, every answer in time.
            NSDictionary *limit = FlycutScanMenuShortcuts(Tree(20, 300, @[V(3)], 19), reader, 30.0, 1000, nil);
            if ([limit[@"complete"] boolValue] || ![limit[@"timedOut"] isEqual:@NO]) return 115;
            delayPerElement = 0.005;
            NSDictionary *budget = FlycutScanMenuShortcuts(Tree(10, 30, @[V(3)], 9), reader, 0.1, 4000, nil);
            if ([budget[@"complete"] boolValue] || ![budget[@"timedOut"] isEqual:@NO]) return 116;
            return 0;
        }
        if ([mode isEqualToString:@"stop"]) {
            // The walk ends as soon as it is told to (another app came forward), and says so.
            __block NSUInteger left = 5;
            NSDictionary *scan = FlycutScanMenuShortcuts(Tree(8, 20, @[V(3)], 2), reader, 5.0, 4000, ^BOOL { return left-- == 0; });
            if ([scan[@"complete"] boolValue] || ![scan[@"stopped"] boolValue] || [scan[@"elements"] unsignedIntegerValue] != 5) {
                fprintf(stderr, "stopped %s after %s elements\n", [[scan[@"stopped"] description] UTF8String], [[scan[@"elements"] description] UTF8String]);
                return 117;
            }
            NSDictionary *full = FlycutScanMenuShortcuts(Tree(8, 20, @[V(3)], 2), reader, 5.0, 4000, ^BOOL { return NO; });
            if (![full[@"complete"] boolValue] || ![full[@"stopped"] isEqual:@NO]) return 118;
            return 0;
        }
        if ([mode isEqualToString:@"fail"]) {
            failMenuBar = YES;
            NSDictionary *scan = FlycutScanMenuShortcuts(Tree(3, 3, @[V(3)], 0), reader, 5.0, 4000, nil);
            if ([scan[@"read"] boolValue] || [scan[@"elements"] unsignedIntegerValue] != 0) return 95;
            if (Yields(scan, OptShiftCmd)) return 96;
            NSDictionary *none = FlycutScanMenuShortcuts([[Node new] autorelease], reader, 5.0, 4000, nil);  // no menu bar
            if ([none[@"read"] boolValue]) return 97;
            return 0;
        }
        return 3;
    }
}
'''

FIXTURE = r'''
#include "PasteTestEnvironmentImplementation.h"
#import <objc/runtime.h>
#import <Carbon/Carbon.h>
#import "AppController.h"
#import "FlycutHotkeyDefaults.h"
#import "FlycutMenuShortcuts.h"
#import "SGHotKeyCenter.h"
#import "SGHotKey.h"
#import "SGKeyCombo.h"

static NSUInteger beeps;
void FCTestNSBeep(void) { beeps++; }

@interface AppController (MenuYieldTest)
- (void)updatePlainPasteHotKeyRegistration;
- (void)watchFrontmostApplicationMenus;
- (void)pollPB:(NSTimer *)timer;
- (NSDictionary *)scanMenuShortcutsOfProcess:(pid_t)pid until:(BOOL (^)(void))stopped;
- (BOOL)accessibilityIsTrusted;
- (NSNotificationCenter *)workspaceNotificationCenter;
- (NSRunningApplication *)frontmostApplicationForPaste;
- (void)hitPlainPasteHotKey:(SGHotKey *)hotKey;
@end

@interface FakeApp : NSObject
@property pid_t pid;
@property(copy) NSString *bundle;
@end
@implementation FakeApp
- (pid_t)processIdentifier { return self.pid; }
- (NSString *)bundleIdentifier { return self.bundle; }
- (NSURL *)bundleURL { return nil; }
- (BOOL)isTerminated { return NO; }
- (NSString *)localizedName { return @"FCMenuTitleMarker-51d2"; }
@end

static NSArray *V(NSInteger m) { return @[@"V", [NSNull null], @(m)]; }

// The keyboard layout. TISCopyCurrentKeyboardLayoutInputSource (and ShortcutRecorder's
// TISCopyCurrentKeyboardInputSource) are redirected here by compile flags: a case picks an
// installed layout for this process; the Mac's own input source is never changed.
static NSString *layoutID = @"com.apple.keylayout.US";
static TISInputSourceRef layoutSource;
static CFIndex layoutBaseline;
static NSUInteger layoutCopies;
TISInputSourceRef FCTestKeyboardLayout(void) {
    if (layoutSource == NULL) {
        CFArrayRef list = TISCreateInputSourceList((CFDictionaryRef)@{(NSString *)kTISPropertyInputSourceID: layoutID}, true);
        if (list == NULL || CFArrayGetCount(list) != 1) { fprintf(stderr, "no keyboard layout %s\n", [layoutID UTF8String]); exit(7); }
        layoutSource = (TISInputSourceRef)CFRetain(CFArrayGetValueAtIndex(list, 0));
        CFRelease(list);
        layoutBaseline = CFGetRetainCount(layoutSource);
    }
    layoutCopies++;
    return (TISInputSourceRef)CFRetain(layoutSource);  // a Copy: the caller releases it
}
static void UseLayout(NSString *identifier) {
    if (layoutSource != NULL) CFRelease(layoutSource);
    layoutSource = NULL;
    layoutID = identifier;
    FCTestKeyboardLayout();
    CFRelease(layoutSource);
}

static NSUInteger trustQueries;
static NSUInteger plainRegistrations, plainUnregistrations, otherUnregistrations;
static BOOL registeredOffMain;
static BOOL FakeRegister(id self, SEL cmd, SGHotKey *hotKey) {
    (void)self; (void)cmd;
    if (![NSThread isMainThread]) registeredOffMain = YES;
    if ([[hotKey identifier] isEqual:@"plainPasteHotKey"]) plainRegistrations++;
    return YES;
}
static void FakeUnregister(id self, SEL cmd, SGHotKey *hotKey) {
    (void)self; (void)cmd;
    if (![NSThread isMainThread]) registeredOffMain = YES;
    if ([[hotKey identifier] isEqual:@"plainPasteHotKey"]) plainUnregistrations++;
    else otherUnregistrations++;
}

// The keyboard focus of the app in front, as Accessibility gives it. AXObserver and the reads
// of the focused element are redirected here by compile flags. Elements are real
// AXUIElementRefs that never reach a process: apps by their fake process numbers, focused
// elements by numbers above any process number (200000 + their row below). Every attribute
// asked for is recorded; values are never asked for.
static NSArray *FocusKinds(void) {
    static NSArray *kinds;
    if (kinds == nil) kinds = [@[
        // name, role, subrole, value can be set (NSNull: the question fails), takes Flycut's paste
        @[@"rename", (id)kAXTextFieldRole, [NSNull null], @YES, @YES],  // the Finder's field for a new name
        @[@"list", (id)kAXOutlineRole, [NSNull null], @NO, @NO],        // a Finder window's file list
        @[@"icons", (id)kAXListRole, [NSNull null], @NO, @NO],
        @[@"search", (id)kAXTextFieldRole, (id)kAXSearchFieldSubrole, @YES, @YES],
        @[@"secure", (id)kAXTextFieldRole, (id)kAXSecureTextFieldSubrole, @YES, @NO],  // a password field
        @[@"document", (id)kAXTextAreaRole, [NSNull null], @YES, @YES],
        @[@"read-only", (id)kAXTextAreaRole, [NSNull null], @NO, @NO],
        @[@"read-only-field", (id)kAXTextFieldRole, [NSNull null], @NO, @NO],
        @[@"settable-unknown", (id)kAXTextFieldRole, [NSNull null], [NSNull null], @NO],
        @[@"combo", (id)kAXComboBoxRole, [NSNull null], @YES, @YES],
        @[@"web-editable", @"AXWebArea", [NSNull null], @YES, @YES],  // an editable web document (a mail being written)
        @[@"web-page", @"AXWebArea", [NSNull null], @NO, @NO],        // a web page to read
        @[@"web-input", (id)kAXTextFieldRole, [NSNull null], @YES, @YES],
        @[@"contenteditable", (id)kAXTextAreaRole, [NSNull null], @YES, @YES],  // WebKit's role for an editable region
        @[@"web-secure", (id)kAXTextFieldRole, (id)kAXSecureTextFieldSubrole, @YES, @NO],
        @[@"group", (id)kAXGroupRole, [NSNull null], @YES, @NO],
        @[@"slider", (id)kAXSliderRole, [NSNull null], @YES, @NO],    // a value that can be set is not text
        @[@"button", (id)kAXButtonRole, [NSNull null], @NO, @NO],
        @[@"static", (id)kAXStaticTextRole, [NSNull null], @NO, @NO],
        @[@"no-role", [NSNull null], [NSNull null], @YES, @NO],
        @[@"odd-role", @42, [NSNull null], @YES, @NO],
        // A browser's page view while its accessibility support is off (Chromium's answers
        // AXScrollArea, and switches that support on when asked for its role).
        @[@"web-view", (id)kAXScrollAreaRole, [NSNull null], @NO, @NO],
        @[@"unreadable", (id)kAXTextFieldRole, [NSNull null], @YES, @NO],  // every request to it fails
        // Its subrole and whether its value can be set answer, the role request fails as a
        // whole (an app that hangs right then): no paste, as for any request that fails.
        @[@"role-unreadable", (id)kAXTextFieldRole, [NSNull null], @YES, @NO],
    ] retain];
    return kinds;
}
static NSUInteger KindIndex(NSString *name) {
    NSArray *kinds = FocusKinds();
    for (NSUInteger i = 0; i < [kinds count]; i++) if ([kinds[i][0] isEqual:name]) return i;
    fprintf(stderr, "no focus kind %s\n", [name UTF8String]);
    exit(8);
}
static NSMutableDictionary *axElements;  // process number -> AXUIElementRef
static AXUIElementRef ElementOf(pid_t pid) {
    @synchronized (axElements) {
        if (axElements[@(pid)] == nil) {
            AXUIElementRef element = AXUIElementCreateApplication(pid);  // no process is asked for it
            axElements[@(pid)] = (id)element;
            CFRelease(element);
        }
        return (AXUIElementRef)axElements[@(pid)];
    }
}
static AXUIElementRef KindElement(NSString *name) { return ElementOf(200000 + (pid_t)KindIndex(name)); }
static pid_t PidOf(AXUIElementRef element) { pid_t pid = 0; AXUIElementGetPid(element, &pid); return pid; }
static id Missing(AXError error) { return [(id)AXValueCreate(kAXValueTypeAXError, &error) autorelease]; }

static NSMutableDictionary *focusOf;            // app pid -> focus kind name (none: nothing has the focus)
static NSMutableSet *focusReadFails, *observerFails, *notificationsUnsupported;
static NSMutableArray *axRegistrations;         // @[observer, pid, notification, refcon], NSValue pointers
static NSMutableArray *liveObservers;           // every observer made, kept so its address stays its own
static NSMutableDictionary *observerSources, *observerCallbacks;
static NSUInteger observersMade, unexpectedAsks, messagingTimeouts;
static float wrongTimeout = -1;
static NSMutableArray *askedRead, *askedSettable;
static NSMutableSet *settableAskedFor;          // the focus kinds asked whether their value can be set
static NSMutableSet *roleAskedFor;              // the focus kinds asked for their role or role description
static NSMutableDictionary *requestsOf;         // focus kind -> its requests in order ("AXRole+AXSubrole", "settable:AXValue")
static NSMutableSet *appAsked;                  // every attribute asked of an application element
static NSMutableDictionary *appFocusReads;      // app pid -> reads of its focused element
static BOOL focusReadOnMain, observerOffMain;
static NSMutableSet *timeoutPids;               // processes whose element got a messaging timeout
static BOOL addedWithoutTimeout;
static NSCondition *focusGate;
static pid_t gatedPid;
static BOOL focusGateOpen;

AXError FCTestAXSetMessagingTimeout(AXUIElementRef element, float timeout) {
    @synchronized (focusOf) { messagingTimeouts++; if (timeout != 0.1f) wrongTimeout = timeout; [timeoutPids addObject:@(PidOf(element))]; }
    return kAXErrorSuccess;
}
AXError FCTestAXCopyMultipleAttributeValues(AXUIElementRef element, CFArrayRef attributes, AXCopyMultipleAttributeOptions options,
                                           CFArrayRef *values) {
    (void)options;
    if ([NSThread isMainThread]) focusReadOnMain = YES;
    pid_t pid = PidOf(element);
    NSMutableArray *out = [NSMutableArray array];
    @synchronized (focusOf) { [askedRead addObjectsFromArray:(NSArray *)attributes]; }
    if (pid < 200000) {
        @synchronized (focusOf) { appFocusReads[@(pid)] = @([appFocusReads[@(pid)] unsignedIntegerValue] + 1); }
        [focusGate lock];
        while (gatedPid == pid && !focusGateOpen) [focusGate wait];
        [focusGate unlock];
        NSString *kind = nil;
        @synchronized (focusOf) {
            if ([focusReadFails containsObject:@(pid)]) return kAXErrorCannotComplete;
            kind = [[focusOf[@(pid)] retain] autorelease];
        }
        @synchronized (focusOf) { [appAsked addObjectsFromArray:(NSArray *)attributes]; }
        for (NSString *attribute in (NSArray *)attributes) {
            BOOL focus = [attribute isEqual:(NSString *)kAXFocusedUIElementAttribute];
            if (!focus) @synchronized (focusOf) { unexpectedAsks++; }
            [out addObject:focus && kind != nil ? (id)KindElement(kind) : Missing(kAXErrorNoValue)];
        }
    } else {
        NSArray *kind = FocusKinds()[pid - 200000];
        @synchronized (focusOf) {
            NSMutableArray *requests = requestsOf[kind[0]];
            if (requests == nil) requestsOf[kind[0]] = requests = [NSMutableArray array];
            [requests addObject:[(NSArray *)attributes componentsJoinedByString:@"+"]];
            if ([(NSArray *)attributes containsObject:(NSString *)kAXRoleAttribute] ||
                [(NSArray *)attributes containsObject:(NSString *)kAXRoleDescriptionAttribute])
                [roleAskedFor addObject:kind[0]];
        }
        if ([kind[0] isEqual:@"unreadable"]) return kAXErrorCannotComplete;
        if ([kind[0] isEqual:@"role-unreadable"] && [(NSArray *)attributes containsObject:(NSString *)kAXRoleAttribute])
            return kAXErrorCannotComplete;
        for (NSString *attribute in (NSArray *)attributes) {
            id value = nil;
            if ([attribute isEqual:(NSString *)kAXRoleAttribute]) value = kind[1];
            else if ([attribute isEqual:(NSString *)kAXSubroleAttribute]) value = kind[2];
            else @synchronized (focusOf) { unexpectedAsks++; }
            [out addObject:value == nil || value == [NSNull null] ? Missing(kAXErrorNoValue) : value];
        }
    }
    *values = (CFArrayRef)[out copy];  // a Copy: the caller releases it
    return kAXErrorSuccess;
}
AXError FCTestAXIsAttributeSettable(AXUIElementRef element, CFStringRef attribute, Boolean *settable) {
    if ([NSThread isMainThread]) focusReadOnMain = YES;
    pid_t pid = PidOf(element);
    @synchronized (focusOf) {
        [askedSettable addObject:(NSString *)attribute];
        if (pid < 200000 || ![(NSString *)attribute isEqual:(NSString *)kAXValueAttribute]) unexpectedAsks++;
        if (pid >= 200000) {
            NSString *name = FocusKinds()[pid - 200000][0];
            [settableAskedFor addObject:name];
            NSMutableArray *requests = requestsOf[name];
            if (requests == nil) requestsOf[name] = requests = [NSMutableArray array];
            [requests addObject:[@"settable:" stringByAppendingString:(NSString *)attribute]];
        } else {
            [appAsked addObject:[@"settable:" stringByAppendingString:(NSString *)attribute]];
        }
    }
    if (pid < 200000) return kAXErrorIllegalArgument;
    if ([FocusKinds()[pid - 200000][0] isEqual:@"unreadable"]) return kAXErrorCannotComplete;
    id answer = FocusKinds()[pid - 200000][3];
    if (answer == [NSNull null]) return kAXErrorCannotComplete;
    *settable = [answer boolValue];
    return kAXErrorSuccess;
}
static void NoPerform(void *info) { (void)info; }
AXError FCTestAXObserverCreate(pid_t application, AXObserverCallback callback, AXObserverRef *outObserver) {
    if (![NSThread isMainThread]) observerOffMain = YES;
    @synchronized (focusOf) {
        if ([observerFails containsObject:@(application)]) return kAXErrorCannotComplete;
        CFMutableDictionaryRef observer = CFDictionaryCreateMutable(NULL, 0, NULL, NULL);
        [liveObservers addObject:(id)observer];
        NSValue *key = [NSValue valueWithPointer:observer];
        CFRunLoopSourceContext context = {0};
        context.perform = NoPerform;
        context.info = observer;  // run loops tell sources apart by their context
        CFRunLoopSourceRef source = CFRunLoopSourceCreate(NULL, 0, &context);
        observerSources[key] = (id)source;
        CFRelease(source);
        observerCallbacks[key] = [NSValue valueWithPointer:(const void *)callback];
        observersMade++;
        *outObserver = (AXObserverRef)observer;  // +1 for the caller, as AXObserverCreate's
    }
    return kAXErrorSuccess;
}
AXError FCTestAXObserverAddNotification(AXObserverRef observer, AXUIElementRef element, CFStringRef notification, void *refcon) {
    if (![NSThread isMainThread]) observerOffMain = YES;
    pid_t pid = PidOf(element);
    @synchronized (focusOf) {
        // A hung app must not hold Flycut up: the app's element waits 0.1 s at most.
        if (![timeoutPids containsObject:@(pid)]) addedWithoutTimeout = YES;
        if ([notificationsUnsupported containsObject:@(pid)]) return kAXErrorNotificationUnsupported;
        [axRegistrations addObject:@[[NSValue valueWithPointer:observer], @(pid), (NSString *)notification, [NSValue valueWithPointer:refcon]]];
    }
    return kAXErrorSuccess;
}
AXError FCTestAXObserverRemoveNotification(AXObserverRef observer, AXUIElementRef element, CFStringRef notification) {
    pid_t pid = PidOf(element);
    @synchronized (focusOf) {
        for (NSArray *r in [[axRegistrations copy] autorelease])
            if ([r[0] pointerValue] == observer && [r[1] intValue] == pid && [r[2] isEqual:(NSString *)notification]) {
                [axRegistrations removeObject:r];
                return kAXErrorSuccess;
            }
    }
    return kAXErrorNotificationNotRegistered;
}
CFRunLoopSourceRef FCTestAXObserverGetRunLoopSource(AXObserverRef observer) {
    @synchronized (focusOf) { return (CFRunLoopSourceRef)observerSources[[NSValue valueWithPointer:observer]]; }
}
static void SetFocus(pid_t pid, NSString *kind) {
    @synchronized (focusOf) { if (kind != nil) focusOf[@(pid)] = kind; else [focusOf removeObjectForKey:@(pid)]; }
}
static NSUInteger FocusReads(pid_t pid) { @synchronized (focusOf) { return [appFocusReads[@(pid)] unsignedIntegerValue]; } }
// The live registrations of an app's notification that reach Flycut: their observer's source
// is in the main run loop.
static NSArray *Delivering(pid_t pid, CFStringRef notification) {
    NSMutableArray *found = [NSMutableArray array];
    @synchronized (focusOf) {
        for (NSArray *r in axRegistrations) {
            if ([r[1] intValue] != pid || ![r[2] isEqual:(NSString *)notification]) continue;
            CFRunLoopSourceRef source = (CFRunLoopSourceRef)observerSources[r[0]];
            if (source != NULL && CFRunLoopContainsSource(CFRunLoopGetMain(), source, kCFRunLoopCommonModes)) [found addObject:r];
        }
    }
    return found;
}
static BOOL Watched(pid_t pid) { return [Delivering(pid, kAXFocusedUIElementChangedNotification) count] > 0; }
static NSUInteger Registered(pid_t pid) {
    NSUInteger n = 0;
    @synchronized (focusOf) { for (NSArray *r in axRegistrations) if ([r[1] intValue] == pid) n++; }
    return n;
}
// AX delivers a notification through the observer's run loop source, on the main thread.
static NSUInteger Deliver(pid_t pid, CFStringRef notification) {
    NSUInteger n = 0;
    for (NSArray *r in Delivering(pid, notification)) {
        AXObserverCallback callback = (AXObserverCallback)[observerCallbacks[r[0]] pointerValue];
        NSString *kind = nil;
        @synchronized (focusOf) { kind = [[focusOf[@(pid)] retain] autorelease]; }
        callback((AXObserverRef)[r[0] pointerValue], kind != nil ? KindElement(kind) : ElementOf(pid), notification, [r[3] pointerValue]);
        n++;
    }
    return n;
}
static NSUInteger FocusTo(pid_t pid, NSString *kind) {
    SetFocus(pid, kind);
    return Deliver(pid, kAXFocusedUIElementChangedNotification);
}
static void OpenFocusGate(void) { [focusGate lock]; focusGateOpen = YES; [focusGate broadcast]; [focusGate unlock]; }

// The clipboard -pollPB: watches: a generation-counted list of real NSPasteboardItems (types only;
// their data is empty). It counts how often its generation is asked for, its types and its items
// are listed, and every read of content. It offers no text or image type to the capture part of
// the poll, so a poll captures nothing here.
@interface YieldBoard : NSObject
@property NSInteger generation;
@property(retain) NSArray *itemTypes;  // the types of each item
@property NSUInteger generationReads, typeListings, listings, contentReads;
@end
@implementation YieldBoard
- (NSInteger)changeCount { self.generationReads++; return self.generation; }
- (NSArray *)pasteboardItems {
    self.listings++;
    NSMutableArray *items = [NSMutableArray array];
    for (NSArray *types in self.itemTypes) {
        NSPasteboardItem *item = [[NSPasteboardItem new] autorelease];
        for (NSString *type in types)
            if (![item setData:[NSData data] forType:type] || ![[item types] containsObject:type]) {
                fprintf(stderr, "the fixture's item refuses the type %s\n", [type UTF8String]);
                exit(9);
            }
        [items addObject:item];
    }
    return items;
}
- (NSArray *)types {
    self.typeListings++;
    NSMutableOrderedSet *all = [NSMutableOrderedSet orderedSet];
    for (NSArray *types in self.itemTypes) [all addObjectsFromArray:types];
    return [all array];
}
- (NSString *)availableTypeFromArray:(NSArray *)types { (void)types; return nil; }
- (NSData *)dataForType:(NSString *)type { (void)type; self.contentReads++; return nil; }
- (NSString *)stringForType:(NSString *)type { (void)type; self.contentReads++; return nil; }
- (id)propertyListForType:(NSString *)type { (void)type; self.contentReads++; return nil; }
// Another app's copy: a new generation with items of these types.
- (void)copyTypes:(NSArray *)itemTypes { self.generation++; self.itemTypes = itemTypes; }
@end
// Clipboard tracking (FlycutOperator's switch): paused or not.
@interface YieldOperator : NSObject
@property BOOL paused;
@end
@implementation YieldOperator
- (bool)storeDisabled { return self.paused; }
@end

@interface YieldController : AppController
@property(retain) NSNotificationCenter *center;
@property(retain) NSNotificationCenter *layoutCenter;  // the distributed center's stand-in
@property(retain) FakeApp *front;
@property BOOL untrusted;
@property(retain) NSMutableArray *scanned;
@property(retain) NSCondition *gate;
@property BOOL gateOpen;
@property(retain) NSMutableSet *failing;
@property(retain) NSMutableSet *cutShort;
@property(retain) NSMutableSet *withoutCommand;
@property(retain) NSMutableDictionary *failuresLeft;  // pid -> menu reads that still get no answer
@property(retain) NSMutableArray *retryDelays;        // each delay Flycut asked for before reading menus again
@property double retryScale;                          // the share of each such delay the fixture waits
@property(retain) NSMutableSet *longWalks;            // pids whose next read walks their menus for 6 s
@property NSUInteger stoppedWalks;                    // such walks that ended early when told to
@property NSUInteger registrationUpdates;             // calls of -updatePlainPasteHotKeyRegistration
@end
@implementation YieldController
- (NSNotificationCenter *)workspaceNotificationCenter { return self.center; }
- (NSNotificationCenter *)keyboardLayoutNotificationCenter { return self.layoutCenter; }
// Another process selects another input source: the distributed notification arrives,
// here from a thread other than the main one.
- (void)postLayoutChangeOffMain {
    dispatch_semaphore_t posted = dispatch_semaphore_create(0);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), ^{
        [self.layoutCenter postNotificationName:(NSString *)kTISNotifySelectedKeyboardInputSourceChanged object:nil];
        dispatch_semaphore_signal(posted);
    });
    dispatch_semaphore_wait(posted, DISPATCH_TIME_FOREVER);
    dispatch_release(posted);
}
- (NSRunningApplication *)frontmostApplicationForPaste { return (id)self.front; }
- (BOOL)accessibilityIsTrusted { trustQueries++; return !self.untrusted; }
- (void)updateMenu {}
// The menus of the fake apps, by process: a scan runs off the main thread, as in Flycut.
// Flycut reads an app's menus again after a delay: each delay is recorded, and the fixture
// waits retryScale of it.
- (void)performSelector:(SEL)selector withObject:(id)object afterDelay:(NSTimeInterval)delay {
    if ([NSStringFromSelector(selector) hasPrefix:@"readFrontmostApplicationMenus"]) {
        @synchronized (self) { [self.retryDelays addObject:@(delay)]; }
        delay *= self.retryScale;
    }
    [super performSelector:selector withObject:object afterDelay:delay];
}
- (NSUInteger)retriesAsked { @synchronized (self) { return [self.retryDelays count]; } }
// An app still busy right after it came forward: its next reads get no answer in time.
- (BOOL)failsOnce:(pid_t)pid {
    @synchronized (self) {
        NSUInteger left = [self.failuresLeft[@(pid)] unsignedIntegerValue];
        if (left == 0) return NO;
        self.failuresLeft[@(pid)] = @(left - 1);
        return YES;
    }
}
- (NSDictionary *)scanMenuShortcutsOfProcess:(pid_t)pid until:(BOOL (^)(void))stopped {
    if ([NSThread isMainThread]) abort();
    @synchronized (self) { [self.scanned addObject:@(pid)]; }
    NSDictionary *unanswered = @{@"read": @NO, @"complete": @NO, @"elements": @0, @"seconds": @0.1, @"timedOut": @YES, @"shortcuts": @[]};
    if (pid != 105 && [self failsOnce:pid]) return unanswered;
    BOOL walk = NO;
    @synchronized (self) { walk = [self.longWalks containsObject:@(pid)]; }
    if (walk) {
        // Menus so large that a walk takes 6 s; it ends early only when told to.
        NSDate *end = [NSDate dateWithTimeIntervalSinceNow:6.0];
        while ([end timeIntervalSinceNow] > 0) {
            if (stopped != nil && stopped()) {
                @synchronized (self) { self.stoppedWalks++; }
                return @{@"read": @YES, @"complete": @NO, @"stopped": @YES, @"elements": @700, @"seconds": @0.3, @"timedOut": @NO, @"shortcuts": @[V(0)]};
            }
            usleep(2000);
        }
        return @{@"read": @YES, @"complete": @NO, @"elements": @4000, @"seconds": @6.0, @"timedOut": @NO, @"shortcuts": @[V(0)]};
    }
    @synchronized (self) { if ([self.failing containsObject:@(pid)]) return unanswered; }
    @synchronized (self) { if ([self.cutShort containsObject:@(pid)]) return @{@"read": @YES, @"complete": @NO, @"elements": @900, @"seconds": @0.5, @"timedOut": @YES, @"shortcuts": @[V(0)]}; }
    @synchronized (self) { if ([self.withoutCommand containsObject:@(pid)]) return @{@"read": @YES, @"complete": @YES, @"elements": @300, @"seconds": @0.05, @"shortcuts": @[V(0)]}; }
    if (pid == 105) {  // a slow app: its scan ends when the test opens the gate
        [self.gate lock];
        while (!self.gateOpen) [self.gate wait];
        [self.gate unlock];
        if ([self failsOnce:pid]) return unanswered;
        return @{@"read": @YES, @"complete": @YES, @"elements": @40, @"seconds": @0.2, @"shortcuts": @[V(0), V(3)]};
    }
    if (pid == 101 || pid == 104) return @{@"read": @YES, @"complete": @YES, @"elements": @366, @"seconds": @0.05, @"shortcuts": @[V(0), V(3), V(2), V(4), V(6)]};
    if (pid == 102) return @{@"read": @YES, @"complete": @YES, @"elements": @361, @"seconds": @0.05, @"shortcuts": @[V(0), V(4), V(1), V(5)]};
    if (pid == 103) return @{@"read": @NO, @"complete": @NO, @"elements": @0, @"seconds": @0.001, @"shortcuts": @[]};
    // Menus that never answer in time: each read runs into the timeout.
    if (pid == 113) return @{@"read": @NO, @"complete": @NO, @"elements": @0, @"seconds": @0.1, @"timedOut": @YES, @"shortcuts": @[]};
    // Menus too large to read within the time budget, every answer in time.
    if (pid == 106) return @{@"read": @YES, @"complete": @NO, @"elements": @1200, @"seconds": @0.5, @"timedOut": @NO, @"shortcuts": @[V(0)]};
    // Cut short too, after the command was found, with an answer that did not come in time.
    if (pid == 112) return @{@"read": @YES, @"complete": @NO, @"elements": @1200, @"seconds": @0.5, @"timedOut": @YES, @"shortcuts": @[V(0), V(3)]};
    // Cut short by the element limit, every answer in time.
    if (pid == 115) return @{@"read": @YES, @"complete": @NO, @"elements": @4000, @"seconds": @0.3, @"timedOut": @NO, @"shortcuts": @[V(0)]};
    // Cut short by the time budget of an app too busy to answer every request in time.
    if (pid == 116) return @{@"read": @YES, @"complete": @NO, @"elements": @900, @"seconds": @0.5, @"timedOut": @YES, @"shortcuts": @[V(0)]};
    // The Finder (Paste, Move Item Here, Paste Item Exactly) and apps with the same menus.
    if ((pid >= 107 && pid <= 111) || pid == 114) return @{@"read": @YES, @"complete": @YES, @"elements": @250, @"seconds": @0.02, @"shortcuts": @[V(0), V(2), V(3)]};
    return @{@"read": @YES, @"complete": @YES, @"elements": @10, @"seconds": @0.01, @"shortcuts": @[]};
}
- (BOOL)plainRegistered { return [self valueForKey:@"plainPasteHotKey"] != nil; }
- (void)updatePlainPasteHotKeyRegistration {
    self.registrationUpdates++;
    [super updatePlainPasteHotKeyRegistration];
}
// The board and the operator -pollPB: uses (instance variables set through the runtime).
- (void)useBoard:(YieldBoard *)board operator:(YieldOperator *)op {
    object_setIvar(self, class_getInstanceVariable([AppController class], "jcPasteboard"), [board retain]);
    object_setIvar(self, class_getInstanceVariable([AppController class], "flycutOperator"), [op retain]);
}
// The status menu or the menu-bar list open (isMenuOpen), or the search window (isSearchWindowDisplayed).
- (void)setFlag:(const char *)name to:(BOOL)value {
    Ivar ivar = class_getInstanceVariable([AppController class], name);
    *(BOOL *)((char *)self + ivar_getOffset(ivar)) = value;
}
- (void)activate:(FakeApp *)app {
    self.front = app;
    [self.center postNotificationName:NSWorkspaceDidActivateApplicationNotification object:nil
                             userInfo:@{NSWorkspaceApplicationKey: app}];
}
@end

static FakeApp *App(pid_t pid, NSString *bundle) { FakeApp *a = [[FakeApp new] autorelease]; a.pid = pid; a.bundle = bundle; return a; }

static void Spin(double seconds) { [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:seconds]]; }
// Spins until done or until that many seconds of wall-clock time have passed (a count of short
// spins takes far longer than its sum on a busy machine).
static BOOL SpinUntil(BOOL (^done)(void), double seconds) {
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:seconds];
    while (!done() && [deadline timeIntervalSinceNow] > 0) Spin(0.01);
    return done();
}
static NSUInteger Scans(YieldController *c, pid_t pid) {
    NSUInteger n = 0;
    @synchronized (c) { for (NSNumber *p in c.scanned) if ([p intValue] == pid) n++; }
    return n;
}
// Waits until the scans of an app have come back to the main thread.
static void Settle(YieldController *c, pid_t pid, NSUInteger scans) {
    for (int i = 0; i < 200 && Scans(c, pid) < scans; i++) Spin(0.01);
    Spin(0.1);
}
// Waits until every focus read queued so far has run and its result has come back to the main
// thread, twice over (a result may queue one more read).
static void MainBarrier(void) {
    __block BOOL done = NO;
    dispatch_async(dispatch_get_main_queue(), ^{ done = YES; });
    for (int i = 0; i < 1000 && !done; i++) Spin(0.005);
}
// Waits until every menu read queued so far has run and its result is back on the main thread.
static void DrainMenuReads(YieldController *c) {
    Ivar ivar = class_getInstanceVariable([AppController class], "menuScanQueue");
    dispatch_queue_t queue = ivar != NULL ? (dispatch_queue_t)object_getIvar(c, ivar) : NULL;
    if (queue != NULL) dispatch_sync(queue, ^{});
    MainBarrier();
}
static void DrainFocus(YieldController *c) {
    Ivar ivar = class_getInstanceVariable([AppController class], "focusReadQueue");
    dispatch_queue_t queue = ivar != NULL ? (dispatch_queue_t)object_getIvar(c, ivar) : NULL;
    for (int round = 0; round < 3; round++) {
        if (queue != NULL) dispatch_sync(queue, ^{});
        MainBarrier();
    }
}
static BOOL WaitForFocusReads(pid_t pid, NSUInteger reads) {
    for (int i = 0; i < 300 && FocusReads(pid) < reads; i++) Spin(0.01);
    return FocusReads(pid) >= reads;
}
static BOOL SetsOnlyAllowed(NSArray *asked, NSSet *allowed) { return [[NSSet setWithArray:asked] isSubsetOfSet:allowed]; }
// What one read asks the focused element, in order (a request for several attributes is one
// entry, their names joined by "+"): its subrole; unless that makes it a password field,
// whether its value can be set; and only for a value that can be set, its role. A request that
// fails ends the read.
static NSArray *ExpectedRequests(NSArray *kind) {
    if ([kind[0] isEqual:@"unreadable"] || [kind[2] isEqual:(id)kAXSecureTextFieldSubrole]) return @[@"AXSubrole"];
    if (![kind[3] isEqual:@YES]) return @[@"AXSubrole", @"settable:AXValue"];
    return @[@"AXSubrole", @"settable:AXValue", @"AXRole"];
}
// The Finder in front; the focus moves to each named kind (from one of the other decision, so
// that each move changes it) and the requests its element got in that read are compared.
static int CheckFocusOrder(YieldController *c, FakeApp *finder, NSArray *names, int code) {
    SetFocus(107, @"list");
    [c activate:finder];
    Settle(c, 107, 1);
    DrainFocus(c);
    for (NSString *name in names) {
        NSArray *kind = FocusKinds()[KindIndex(name)];
        FocusTo(107, [kind[4] boolValue] ? @"list" : @"rename");
        DrainFocus(c);
        @synchronized (focusOf) { [requestsOf removeObjectForKey:name]; }
        if (FocusTo(107, name) == 0) { fprintf(stderr, "no focus change reaches Flycut\n"); return code; }
        DrainFocus(c);
        NSArray *asked = nil;
        @synchronized (focusOf) { asked = [[(requestsOf[name] ?: @[]) copy] autorelease]; }
        if (![asked isEqual:ExpectedRequests(kind)]) {
            fprintf(stderr, "%s in focus: asked [%s], expected [%s]\n", [name UTF8String], [[asked componentsJoinedByString:@", "] UTF8String],
                    [[ExpectedRequests(kind) componentsJoinedByString:@", "] UTF8String]);
            return code + 1;
        }
        if ([c plainRegistered] != [kind[4] boolValue]) {
            fprintf(stderr, "%s in focus: registered %d\n", [name UTF8String], [c plainRegistered]);
            return code + 2;
        }
    }
    return 0;
}

static int RunMode(int argc, const char **argv);

// A mode passes only by returning 0 to main(), which then writes the fixture's last line; the
// tests require that line. An exit status keeps only the low 8 bits of a return code (256 exits
// with 0), and a process that ends anywhere else writes no such line.
int main(int argc, const char **argv)
{
    int status = RunMode(argc, argv);
    if (status == 0) fprintf(stderr, "FCYieldFixtureDone %s\n", argv[1]);
    return status;
}

static int RunMode(int argc, const char **argv) { @autoreleasepool {
    if (argc != 2) return 2;
    NSString *mode = @(argv[1]);
    method_setImplementation(class_getInstanceMethod([SGHotKeyCenter class], @selector(registerHotKey:)), (IMP)FakeRegister);
    method_setImplementation(class_getInstanceMethod([SGHotKeyCenter class], @selector(unregisterHotKey:)), (IMP)FakeUnregister);
    YieldController *c = [[YieldController new] autorelease];
    c.center = [[NSNotificationCenter new] autorelease];
    c.layoutCenter = [[NSNotificationCenter new] autorelease];
    c.scanned = [NSMutableArray array];
    c.gate = [[NSCondition new] autorelease];
    c.failing = [NSMutableSet set];
    c.cutShort = [NSMutableSet set];
    c.withoutCommand = [NSMutableSet set];
    c.failuresLeft = [NSMutableDictionary dictionary];
    c.retryDelays = [NSMutableArray array];
    c.retryScale = 1.0;
    c.longWalks = [NSMutableSet set];
    UseLayout(@"com.apple.keylayout.US");
    FakeApp *textEdit = App(101, @"com.apple.TextEdit"), *terminal = App(102, @"com.apple.Terminal");
    FakeApp *failing = App(103, @"org.example.failing"), *slow = App(105, @"org.example.slow");
    FakeApp *cut = App(106, @"org.example.huge-menus");
    FakeApp *flycut = App([[NSProcessInfo processInfo] processIdentifier], @"com.generalarcade.flycut");
    FakeApp *finder = App(107, @"com.apple.finder"), *noFocus = App(108, @"org.example.no-focus-notifications");
    FakeApp *noObserver = App(109, @"org.example.no-observer");
    FakeApp *busy = App(111, @"org.example.busy-at-launch"), *cutWithCommand = App(112, @"org.example.huge-menus-with-command");
    FakeApp *noAnswer = App(113, @"org.example.no-answer"), *endless = App(115, @"org.example.endless-menus");
    FakeApp *busyCut = App(116, @"org.example.huge-menus-busy"), *longWalk = App(114, @"org.example.long-walk");
    axElements = [NSMutableDictionary new];
    focusOf = [NSMutableDictionary new];
    focusReadFails = [NSMutableSet new]; observerFails = [NSMutableSet new]; notificationsUnsupported = [NSMutableSet new];
    axRegistrations = [NSMutableArray new]; liveObservers = [NSMutableArray new];
    observerSources = [NSMutableDictionary new]; observerCallbacks = [NSMutableDictionary new];
    askedRead = [NSMutableArray new]; askedSettable = [NSMutableArray new]; settableAskedFor = [NSMutableSet new];
    roleAskedFor = [NSMutableSet new]; requestsOf = [NSMutableDictionary new]; appAsked = [NSMutableSet new];
    appFocusReads = [NSMutableDictionary new];
    timeoutPids = [NSMutableSet new];
    focusGate = [NSCondition new];
    c.front = terminal;
    c.untrusted = [mode isEqual:@"untrusted"] || [mode isEqual:@"focus-untrusted"];

    if ([mode isEqual:@"launch"]) {
        [c applicationDidFinishLaunching:nil];
        Settle(c, 102, 1);
        if (Scans(c, 102) != 1 || ![c plainRegistered]) return 10;  // the app in front at launch is read
        [c activate:textEdit];
        Settle(c, 101, 1);
        if ([c plainRegistered]) { fprintf(stderr, "launch did not watch activations\n"); return 11; }
        return 0;
    }
    if ([mode isEqual:@"untrusted"]) {
        // Without Accessibility Flycut cannot paste: it neither takes the hotkey nor reads menus.
        [c updatePlainPasteHotKeyRegistration];
        [c watchFrontmostApplicationMenus];
        [c activate:textEdit];
        Spin(0.3);
        if ([c.scanned count] != 0) { fprintf(stderr, "menus read without Accessibility access\n"); return 40; }
        if ([c plainRegistered] || plainRegistrations != 0) { fprintf(stderr, "registered without Accessibility access\n"); return 41; }
        // Allowed later: taken at the next activation, and that app's menus are read.
        c.untrusted = NO;
        [c activate:terminal];
        Settle(c, 102, 1);
        if (![c plainRegistered] || Scans(c, 102) != 1) return 42;
        // Taken away again: released at the next activation, nothing read.
        c.untrusted = YES;
        [c activate:textEdit];
        Spin(0.3);
        if ([c plainRegistered] || Scans(c, 101) != 0) return 48;
        // Asked at activations only: recorder changes and finished reads do not ask again.
        NSUInteger asked = trustQueries;
        for (int i = 0; i < 3; i++) [c updatePlainPasteHotKeyRegistration];
        if (trustQueries != asked) { fprintf(stderr, "Accessibility asked %lu times outside activations\n", (unsigned long)(trustQueries - asked)); return 49; }
        return 0;
    }
    if ([mode isEqual:@"focus-untrusted"]) {
        // Without Accessibility nothing changes: no hotkey, no menus read, no focus followed,
        // whatever has the focus.
        SetFocus(107, @"rename");
        [c updatePlainPasteHotKeyRegistration];
        [c watchFrontmostApplicationMenus];
        [c activate:finder];
        Spin(0.3);
        DrainFocus(c);
        if ([c plainRegistered] || plainRegistrations != 0) { fprintf(stderr, "registered without Accessibility access\n"); return 100; }
        if (observersMade != 0 || [axRegistrations count] != 0) { fprintf(stderr, "a focus followed without Accessibility access\n"); return 101; }
        if ([askedRead count] != 0 || [askedSettable count] != 0 || FocusReads(107) != 0) { fprintf(stderr, "a focus read without Accessibility access\n"); return 102; }
        return 0;
    }
    [c updatePlainPasteHotKeyRegistration];
    [c watchFrontmostApplicationMenus];
    Settle(c, 102, 1);
    if (![c plainRegistered] || plainRegistrations != 1) { fprintf(stderr, "Terminal in front: registered %d\n", [c plainRegistered]); return 12; }

    if ([mode isEqual:@"yield"]) {
        [c activate:textEdit];
        Settle(c, 101, 1);
        if ([c plainRegistered] || plainUnregistrations != 1) { fprintf(stderr, "TextEdit in front: still registered\n"); return 20; }
        [c activate:terminal];
        // Terminal's menus are known: Flycut takes the hotkey back at once, before the new read.
        if (![c plainRegistered]) { fprintf(stderr, "not back at once for a known app\n"); return 21; }
        Settle(c, 102, 2);
        if (![c plainRegistered] || Scans(c, 102) != 2) return 22;  // read again on each activation
        [c activate:textEdit];
        if ([c plainRegistered]) { fprintf(stderr, "a known app's command did not get the key at once\n"); return 23; }
        Settle(c, 101, 2);
        if ([c plainRegistered] || plainRegistrations != 2 || plainUnregistrations != 2) {
            fprintf(stderr, "%lu registrations, %lu unregistrations\n", (unsigned long)plainRegistrations, (unsigned long)plainUnregistrations);
            return 24;
        }
        return 0;
    }
    if ([mode isEqual:@"bezel-never-yields"]) {
        // TextEdit's menus also have Control-Option-Command-V (the bezel's): it stays Flycut's.
        [c activate:textEdit];
        Settle(c, 101, 1);
        if ([c plainRegistered]) return 25;
        if (otherUnregistrations != 0) { fprintf(stderr, "another hotkey was released\n"); return 26; }
        return 0;
    }
    if ([mode isEqual:@"failed-read"]) {
        [c activate:failing];
        Settle(c, 103, 1);
        if (![c plainRegistered] || plainUnregistrations != 0) return 30;
        return 0;
    }
    if ([mode isEqual:@"failed-reread"]) {
        [c activate:textEdit];
        Settle(c, 101, 1);
        if ([c plainRegistered]) return 33;
        [c activate:terminal];
        Settle(c, 102, 2);
        // TextEdit's menus cannot be read this time: the last complete read still counts.
        @synchronized (c) { [c.failing addObject:@101]; }
        [c activate:textEdit];
        Settle(c, 101, 2);
        if ([c plainRegistered]) { fprintf(stderr, "a failed read dropped the last complete one\n"); return 34; }
        // A read cut short keeps it as well.
        @synchronized (c) { [c.failing removeObject:@101]; [c.cutShort addObject:@101]; }
        [c activate:terminal];
        Settle(c, 102, 3);
        [c activate:textEdit];
        Settle(c, 101, 3);
        if ([c plainRegistered]) { fprintf(stderr, "a cut-short read replaced the last complete one\n"); return 37; }
        // A complete read replaces it: TextEdit's menus without the command now.
        @synchronized (c) { [c.cutShort removeObject:@101]; [c.withoutCommand addObject:@101]; }
        [c activate:terminal];
        Settle(c, 102, 4);
        [c activate:textEdit];
        Settle(c, 101, 4);
        if (![c plainRegistered]) { fprintf(stderr, "a complete read did not replace the earlier one\n"); return 38; }
        return 0;
    }
    if ([mode isEqual:@"cut-short"]) {
        [c activate:cut];
        Settle(c, 106, 1);
        if (![c plainRegistered] || plainUnregistrations != 0) return 32;
        return 0;
    }
    if ([mode isEqual:@"flycut-in-front"]) {
        [c activate:textEdit];
        Settle(c, 101, 1);
        [c activate:flycut];
        Spin(0.3);
        if (![c plainRegistered]) { fprintf(stderr, "no hotkey while Flycut is in front\n"); return 35; }
        if (Scans(c, flycut.pid) != 0) { fprintf(stderr, "Flycut read its own menus\n"); return 36; }
        return 0;
    }
    if ([mode isEqual:@"not-wanted"]) {
        // A cleared plain-text hotkey, or one on the bezel's keys, needs no menus: none are read.
        NSUserDefaults *defaults = [NSUserDefaults standardUserDefaults];
        [defaults setObject:FlycutHotkeyValue(-1, 0) forKey:FlycutPlainPasteHotkeyKey];
        [c updatePlainPasteHotKeyRegistration];
        if ([c plainRegistered]) return 57;
        [c activate:textEdit];
        Spin(0.3);
        if (Scans(c, 101) != 0) { fprintf(stderr, "menus read for a cleared hotkey\n"); return 58; }
        [defaults setObject:FlycutBezelHotkeyDefault() forKey:FlycutPlainPasteHotkeyKey];
        [c updatePlainPasteHotKeyRegistration];
        [c activate:terminal];
        Spin(0.3);
        if (Scans(c, 102) != 1 || [c plainRegistered]) { fprintf(stderr, "menus read for a hotkey the bezel's wins over\n"); return 59; }
        // Wanted again: the app in front is read at once, not only at its next activation.
        [defaults setObject:FlycutPlainPasteHotkeyDefault() forKey:FlycutPlainPasteHotkeyKey];
        [c updatePlainPasteHotKeyRegistration];
        if (![c plainRegistered]) return 60;
        Settle(c, 102, 2);
        if (Scans(c, 102) != 2) { fprintf(stderr, "the app in front was not read when the hotkey came back\n"); return 61; }
        // Once per activation.
        [c updatePlainPasteHotKeyRegistration];
        Spin(0.2);
        if (Scans(c, 102) != 2) return 62;
        return 0;
    }
    if ([mode isEqual:@"layouts"]) {
        // Russian, Greek and Hebrew layouts and "Dvorak - QWERTY Command" type a Latin v with
        // Command on the V key: TextEdit's Paste and Match Style is on the hotkey's key there and
        // keeps it. Plain Dvorak types k there (its v is on another key): Flycut keeps it.
        NSArray *cases = @[@[@"com.apple.keylayout.US", @YES], @[@"com.apple.keylayout.Russian", @YES],
                           @[@"com.apple.keylayout.Greek", @YES], @[@"com.apple.keylayout.Hebrew", @YES],
                           @[@"com.apple.keylayout.DVORAK-QWERTYCMD", @YES], @[@"com.apple.keylayout.Dvorak", @NO]];
        NSUInteger round = 0;
        for (NSArray *one in cases) {
            round++;
            UseLayout(one[0]);
            layoutCopies = 0;
            [c activate:textEdit];
            Settle(c, 101, round);
            if ([c plainRegistered] == [one[1] boolValue]) {
                fprintf(stderr, "%s: registered %d with TextEdit in front\n", [one[0] UTF8String], [c plainRegistered]);
                return 63;
            }
            if (layoutCopies == 0) { fprintf(stderr, "%s: the keyboard layout was not asked\n", [one[0] UTF8String]); return 64; }
            [c activate:terminal];
            Settle(c, 102, round + 1);
            if (![c plainRegistered]) return 65;
        }
        return 0;
    }
    if ([mode isEqual:@"layout-change"]) {
        // TextEdit in front keeps its Paste and Match Style on the V key. The user picks
        // Dvorak (k on that key, v elsewhere) while TextEdit stays in front: Flycut takes the
        // hotkey at once, on the main thread, from what it read before; back to US, it gives
        // way again.
        [c activate:textEdit];
        Settle(c, 101, 1);
        if ([c plainRegistered]) return 70;
        UseLayout(@"com.apple.keylayout.Dvorak");
        [c postLayoutChangeOffMain];
        for (int i = 0; i < 100 && ![c plainRegistered]; i++) Spin(0.01);
        if (![c plainRegistered]) { fprintf(stderr, "a keyboard layout change was not noticed\n"); return 71; }
        if (registeredOffMain) { fprintf(stderr, "registered off the main thread\n"); return 72; }
        UseLayout(@"com.apple.keylayout.US");
        [c postLayoutChangeOffMain];
        for (int i = 0; i < 100 && [c plainRegistered]; i++) Spin(0.01);
        if ([c plainRegistered] || registeredOffMain) return 73;
        if (Scans(c, 101) != 1) { fprintf(stderr, "a layout change read the menus again\n"); return 74; }
        // Once Flycut quits, a layout change takes no hotkey.
        [c applicationWillTerminate:nil];
        UseLayout(@"com.apple.keylayout.Dvorak");
        [c postLayoutChangeOffMain];
        Spin(0.3);
        if ([c plainRegistered]) { fprintf(stderr, "a layout change after quitting took the hotkey\n"); return 75; }
        return 0;
    }
    if ([mode isEqual:@"layout-released"]) {
        // Every look at the keyboard layout gives its reference back.
        for (int i = 0; i < 5; i++) {
            [c activate:textEdit];
            Settle(c, 101, i + 1);
            [c activate:terminal];
            Settle(c, 102, i + 2);
        }
        if (layoutCopies == 0) return 66;
        if (CFGetRetainCount(layoutSource) != layoutBaseline) {
            fprintf(stderr, "%lu looks, %ld references kept\n", (unsigned long)layoutCopies, (long)(CFGetRetainCount(layoutSource) - layoutBaseline));
            return 67;
        }
        return 0;
    }
    if ([mode isEqual:@"stale"]) {
        // The slow app's menus (with the command) come back after Terminal is in front again.
        [c activate:slow];
        for (int i = 0; i < 100 && Scans(c, 105) == 0; i++) Spin(0.01);
        if (Scans(c, 105) != 1) return 43;
        // Meanwhile TextEdit and then Terminal come forward: TextEdit's read, not begun yet,
        // is dropped; Terminal is known and registered at once.
        [c activate:textEdit];
        [c activate:terminal];
        if (![c plainRegistered]) return 44;
        [c.gate lock]; c.gateOpen = YES; [c.gate broadcast]; [c.gate unlock];
        Settle(c, 102, 2);
        if (![c plainRegistered]) { fprintf(stderr, "a stale read released the hotkey\n"); return 45; }
        if (Scans(c, 101) != 0) { fprintf(stderr, "a superseded read ran\n"); return 47; }
        // Its result is kept for that app.
        [c activate:slow];
        if ([c plainRegistered]) return 46;
        return 0;
    }
    if ([mode isEqual:@"hotkey-change"]) {
        // Terminal has Shift-Command-V (Paste Selection). Recording that combination for the
        // plain-text paste makes Flycut give way at once, from what it read before.
        [[NSUserDefaults standardUserDefaults] setObject:FlycutHotkeyValue(9, NSEventModifierFlagShift | NSEventModifierFlagCommand)
                                                  forKey:FlycutPlainPasteHotkeyKey];
        [c updatePlainPasteHotKeyRegistration];
        if ([c plainRegistered]) return 50;
        if (Scans(c, 102) != 1) return 51;
        [[NSUserDefaults standardUserDefaults] setObject:FlycutPlainPasteHotkeyDefault() forKey:FlycutPlainPasteHotkeyKey];
        [c updatePlainPasteHotKeyRegistration];
        if (![c plainRegistered]) return 52;
        return 0;
    }
    if ([mode isEqual:@"terminated"]) {
        [c activate:textEdit];
        Settle(c, 101, 1);
        if ([c plainRegistered]) return 55;
        [c.center postNotificationName:NSWorkspaceDidTerminateApplicationNotification object:nil
                              userInfo:@{NSWorkspaceApplicationKey: textEdit}];
        // A new process with the same number is not TextEdit: what was read is gone with it.
        FakeApp *reused = App(101, @"com.apple.TextEdit");
        c.front = reused;
        [c.center postNotificationName:NSWorkspaceDidActivateApplicationNotification object:nil
                              userInfo:@{NSWorkspaceApplicationKey: reused}];
        if (![c plainRegistered]) { fprintf(stderr, "a terminated app's menus applied to a new process\n"); return 56; }
        return 0;
    }

    // The keyboard focus inside an app with its own command on the keys (the Finder's Paste
    // Item Exactly): text in focus takes Flycut's paste, anything else keeps the app's command.
    if ([mode isEqual:@"focus-text"]) {
        SetFocus(107, @"rename");  // the Finder's field for a new file name
        [c activate:finder];
        Settle(c, 107, 1);
        DrainFocus(c);
        if (![c plainRegistered]) { fprintf(stderr, "a text field in focus: the Finder's own command got the key\n"); return 110; }
        if (!Watched(107)) { fprintf(stderr, "the Finder's focus is not followed\n"); return 111; }
        if (registeredOffMain || observerOffMain) { fprintf(stderr, "registered or watched off the main thread\n"); return 112; }
        if (addedWithoutTimeout || wrongTimeout >= 0) { fprintf(stderr, "the observer was added without the 0.1 s timeout\n"); return 114; }
        return 0;
    }
    if ([mode isEqual:@"focus-other"]) {
        SetFocus(107, @"list");  // a Finder window's file list
        [c activate:finder];
        Settle(c, 107, 1);
        DrainFocus(c);
        if ([c plainRegistered]) { fprintf(stderr, "a file list in focus: Flycut kept the Finder's command's keys\n"); return 113; }
        return 0;
    }
    if ([mode isEqual:@"plain-only-clipboard"]) {
        // Microsoft Word's document is no editable text to Accessibility, and its "Paste and Match
        // Formatting" on the keys refuses a clipboard of plain text alone. While the clipboard holds
        // nothing but plain text, Flycut keeps its hotkey in an app with its own command wherever the
        // focus is; formatted text or anything else on it leaves the keys to the app's command again.
        YieldBoard *board = [[YieldBoard new] autorelease];
        YieldOperator *op = [[YieldOperator new] autorelease];
        board.generation = 40;
        board.itemTypes = @[@[NSPasteboardTypeRTF, NSPasteboardTypeString]];
        [c useBoard:board operator:op];
        [c pollPB:nil];
        SetFocus(107, @"list");  // a Finder window's file list
        [c activate:finder];
        Settle(c, 107, 1);
        DrainFocus(c);
        if ([c plainRegistered]) { fprintf(stderr, "formatted text: Flycut kept the keys of the Finder's command\n"); return 230; }
        [board copyTypes:@[@[NSPasteboardTypeString]]];
        [c pollPB:nil];
        if (![c plainRegistered]) { fprintf(stderr, "plain text alone: the app's command kept the keys\n"); return 231; }
        if (!Watched(107)) { fprintf(stderr, "the focus is no longer followed\n"); return 232; }
        NSUInteger listings = board.listings, typeListings = board.typeListings, generationReads = board.generationReads;
        for (int i = 0; i < 3; i++) [c pollPB:nil];
        if (board.listings != listings) { fprintf(stderr, "the clipboard's items listed again without a change\n"); return 233; }
        // A poll without a clipboard change asks for the generation once, as it did before.
        if (board.typeListings != typeListings || board.generationReads != generationReads + 3) {
            fprintf(stderr, "3 polls without a change: %lu generation reads, %lu type listings\n",
                    (unsigned long)(board.generationReads - generationReads), (unsigned long)(board.typeListings - typeListings));
            return 242;
        }
        NSString *transient = @"org.nspasteboard.TransientType", *concealed = @"org.nspasteboard.ConcealedType";
        // One copy after the other: the types of each item, whether Flycut keeps the hotkey, and
        // whether the items are listed (only for a clipboard with text and no file).
        NSArray *copies = @[
            @[@[@[NSPasteboardTypeHTML, NSPasteboardTypeString]], @NO, @YES],  // a mail preview: Word's command pastes it
            @[@[@[NSPasteboardTypeString, @"public.utf16-external-plain-text", @"public.utf16-plain-text"]], @YES, @YES],
            @[@[@[NSPasteboardTypeString, @"com.example.private-editor-data"]], @NO, @YES],  // an unknown type
            @[@[@[NSPasteboardTypeString, concealed, @"org.nspasteboard.source"]], @YES, @YES],  // a password manager's copy
            @[@[@[NSPasteboardTypeFileURL, NSPasteboardTypeString]], @NO, @NO],  // a file from the Finder
            @[@[@[NSPasteboardTypeString, transient]], @YES, @YES],  // Flycut's own plain item while it pastes
            @[@[@[NSPasteboardTypeString], @[NSPasteboardTypeString]], @NO, @YES],  // two items
            @[@[@[NSPasteboardTypeFileURL], @[NSPasteboardTypeFileURL], @[NSPasteboardTypeString]], @NO, @NO],  // files
            @[@[@[NSPasteboardTypePNG]], @NO, @NO],  // a picture
            @[@[@[NSPasteboardTypeString]], @YES, @YES],
            @[@[], @NO, @NO],  // an empty clipboard
        ];
        for (NSUInteger i = 0; i < [copies count]; i++) {
            NSUInteger before = board.listings;
            [board copyTypes:copies[i][0]];
            [c pollPB:nil];
            if ([c plainRegistered] != [copies[i][1] boolValue]) {
                fprintf(stderr, "copy %lu (%s): registered %d\n", (unsigned long)i, [[copies[i][0] description] UTF8String], [c plainRegistered]);
                return 234;
            }
            if ((board.listings != before) != [copies[i][2] boolValue]) {
                fprintf(stderr, "copy %lu (%s): items listed %lu times\n", (unsigned long)i, [[copies[i][0] description] UTF8String],
                        (unsigned long)(board.listings - before));
                return 241;
            }
        }
        // Clipboard tracking paused: the hotkey still follows the clipboard.
        op.paused = YES;
        [board copyTypes:@[@[NSPasteboardTypeString]]];
        [c pollPB:nil];
        if (![c plainRegistered]) { fprintf(stderr, "tracking paused: plain text alone left the keys to the app\n"); return 235; }
        [board copyTypes:@[@[NSPasteboardTypeRTF, NSPasteboardTypeString]]];
        [c pollPB:nil];
        if ([c plainRegistered]) { fprintf(stderr, "tracking paused: formatted text kept Flycut's hotkey\n"); return 236; }
        op.paused = NO;
        // The status menu or the menu-bar list open, or the search window: capture waits, the
        // hotkey still follows the clipboard, and a poll without a change asks for nothing more.
        [c setFlag:"isMenuOpen" to:YES];
        [board copyTypes:@[@[NSPasteboardTypeString]]];
        [c pollPB:nil];
        if (![c plainRegistered]) { fprintf(stderr, "list open: plain text alone left the keys to the app\n"); return 243; }
        [board copyTypes:@[@[NSPasteboardTypeRTF, NSPasteboardTypeString]]];
        [c pollPB:nil];
        if ([c plainRegistered]) { fprintf(stderr, "list open: formatted text kept Flycut's hotkey\n"); return 244; }
        listings = board.listings; typeListings = board.typeListings; generationReads = board.generationReads;
        [c pollPB:nil];
        if (board.listings != listings || board.typeListings != typeListings || board.generationReads != generationReads + 1) {
            fprintf(stderr, "list open, no change: the poll asked for more than the generation\n");
            return 245;
        }
        [c setFlag:"isMenuOpen" to:NO];
        [c setFlag:"isSearchWindowDisplayed" to:YES];
        [board copyTypes:@[@[NSPasteboardTypeString]]];
        [c pollPB:nil];
        if (![c plainRegistered]) { fprintf(stderr, "search window open: plain text alone left the keys to the app\n"); return 246; }
        [c setFlag:"isSearchWindowDisplayed" to:NO];
        // Another app with its own command comes forward while the clipboard holds plain text alone.
        [board copyTypes:@[@[NSPasteboardTypeString]]];
        [c pollPB:nil];
        SetFocus(101, @"static");
        [c activate:textEdit];
        Settle(c, 101, 1);
        DrainFocus(c);
        if (![c plainRegistered]) { fprintf(stderr, "TextEdit with plain text alone: its command kept the keys\n"); return 237; }
        // Without Accessibility Flycut cannot paste: the keys stay the app's.
        c.untrusted = YES;
        [c activate:finder];
        Spin(0.3);
        DrainFocus(c);
        if ([c plainRegistered]) { fprintf(stderr, "without Accessibility: registered for plain text\n"); return 238; }
        if (board.contentReads != 0) { fprintf(stderr, "%lu reads of the clipboard's content\n", (unsigned long)board.contentReads); return 239; }
        if (registeredOffMain) return 240;
        return 0;
    }
    if ([mode isEqual:@"clipboard-kind-unchanged"]) {
        // A new copy of the same kind as the one before decides nothing again: no registration
        // update, no hotkey registered or released, no Accessibility request, no look at the
        // keyboard layout and no log line. Only a change between plain text alone and anything
        // else does (plain-only-clipboard).
        YieldBoard *board = [[YieldBoard new] autorelease];
        YieldOperator *op = [[YieldOperator new] autorelease];
        board.generation = 60;
        board.itemTypes = @[@[NSPasteboardTypeRTF, NSPasteboardTypeString]];
        [c useBoard:board operator:op];
        [c pollPB:nil];
        SetFocus(107, @"list");  // a Finder window's file list
        [c activate:finder];
        Settle(c, 107, 1);
        DrainFocus(c);
        if ([c plainRegistered] || !Watched(107)) { fprintf(stderr, "formatted text: Flycut kept the keys of the Finder's command\n"); return 250; }
        NSArray *rounds = @[
            @[@[@[NSPasteboardTypeRTF, NSPasteboardTypeString]], @[@[NSPasteboardTypeHTML, NSPasteboardTypeString]],
              @[@[NSPasteboardTypeString, NSPasteboardTypeURL]], @[@[NSPasteboardTypeString], @[NSPasteboardTypeString]],
              @[@[NSPasteboardTypeFileURL, NSPasteboardTypeString]], @[@[NSPasteboardTypePNG]], @[]],
            @[@[@[NSPasteboardTypeString]], @[@[NSPasteboardTypeString, @"org.nspasteboard.ConcealedType"]],
              @[@[NSPasteboardTypeString, @"public.utf16-plain-text"]]],
        ];
        for (NSUInteger round = 0; round < [rounds count]; round++) {
            if (round == 1) {
                // Plain text alone takes the keys, with one update; further plain copies change nothing.
                NSUInteger updates = c.registrationUpdates;
                [board copyTypes:@[@[NSPasteboardTypeString]]];
                [c pollPB:nil];
                DrainFocus(c);
                if (![c plainRegistered] || c.registrationUpdates != updates + 1) {
                    fprintf(stderr, "plain text alone: registered %d after %lu updates\n", [c plainRegistered],
                            (unsigned long)(c.registrationUpdates - updates));
                    return 251;
                }
            }
            NSUInteger updates = c.registrationUpdates, registrations = plainRegistrations, unregistrations = plainUnregistrations;
            NSUInteger reads = FocusReads(107), scans = Scans(c, 107), observers = observersMade, timeouts = messagingTimeouts;
            NSUInteger layouts = layoutCopies, trusts = trustQueries, asked = 0, settable = 0;
            @synchronized (focusOf) { asked = [askedRead count]; settable = [askedSettable count]; }
            BOOL registered = [c plainRegistered];
            fprintf(stderr, "same kind %lu: begin\n", (unsigned long)round);
            for (NSArray *copy in rounds[round]) {
                NSUInteger typeListings = board.typeListings;
                [board copyTypes:copy];
                [c pollPB:nil];
                if (board.typeListings == typeListings) { fprintf(stderr, "a new copy was not looked at\n"); return 252; }
            }
            DrainFocus(c);
            fprintf(stderr, "same kind %lu: end\n", (unsigned long)round);
            if (c.registrationUpdates != updates) {
                fprintf(stderr, "round %lu: %lu registration updates for copies of the same kind\n", (unsigned long)round,
                        (unsigned long)(c.registrationUpdates - updates));
                return 253;
            }
            if (plainRegistrations != registrations || plainUnregistrations != unregistrations || [c plainRegistered] != registered) {
                fprintf(stderr, "round %lu: the hotkey was registered or released\n", (unsigned long)round);
                return 254;
            }
            NSUInteger askedNow = 0, settableNow = 0;
            @synchronized (focusOf) { askedNow = [askedRead count]; settableNow = [askedSettable count]; }
            if (FocusReads(107) != reads || Scans(c, 107) != scans || observersMade != observers || messagingTimeouts != timeouts ||
                askedNow != asked || settableNow != settable || trustQueries != trusts) {
                fprintf(stderr, "round %lu: an Accessibility request for copies of the same kind\n", (unsigned long)round);
                return 255;
            }
            if (layoutCopies != layouts) { fprintf(stderr, "round %lu: the keyboard layout was looked at\n", (unsigned long)round); return 248; }
        }
        if (board.contentReads != 0) { fprintf(stderr, "%lu reads of the clipboard's content\n", (unsigned long)board.contentReads); return 249; }
        return 0;
    }
    if ([mode isEqual:@"press-unregisters-itself"]) {
        // A key press right after a copy: the press's own catch-up poll sees the new copy, which
        // can release the very hotkey whose press is being handled. The hotkey center holds the
        // pressed hotkey for the call (its list of hotkeys, autoreleased), and the press then
        // ends as it would have: a file on the clipboard has no text, so the alert sound and
        // nothing pasted. The app's command gets the next press.
        YieldBoard *board = [[YieldBoard new] autorelease];
        YieldOperator *op = [[YieldOperator new] autorelease];
        board.generation = 70;
        board.itemTypes = @[@[NSPasteboardTypeString]];
        [c useBoard:board operator:op];
        [c pollPB:nil];
        SetFocus(107, @"list");
        [c activate:finder];
        Settle(c, 107, 1);
        DrainFocus(c);
        if (![c plainRegistered]) { fprintf(stderr, "plain text alone: the app's command kept the keys\n"); return 175; }
        SGHotKey *pressed = [[[c valueForKey:@"plainPasteHotKey"] retain] autorelease];
        NSUInteger unregistrations = plainUnregistrations, beepsBefore = beeps;
        [board copyTypes:@[@[NSPasteboardTypeFileURL, NSPasteboardTypeString]]];  // a file from the Finder, not polled yet
        fprintf(stderr, "press: begin\n");
        [pressed invoke];
        fprintf(stderr, "press: end\n");
        if (plainUnregistrations != unregistrations + 1 || [c plainRegistered]) {
            fprintf(stderr, "the press's catch-up did not release its own hotkey: %lu releases, registered %d\n",
                    (unsigned long)(plainUnregistrations - unregistrations), [c plainRegistered]);
            return 176;
        }
        if (beeps != beepsBefore + 1) { fprintf(stderr, "%lu alert sounds for a press with a file on the clipboard\n", (unsigned long)(beeps - beepsBefore)); return 177; }
        if ([pressed target] != c || [pressed action] != @selector(hitPlainPasteHotKey:)) return 178;
        if (board.contentReads != 0) { fprintf(stderr, "%lu reads of the clipboard's content\n", (unsigned long)board.contentReads); return 179; }
        return 0;
    }
    if ([mode isEqual:@"focus-flip"]) {
        // The focus moves inside the Finder, which stays in front: no activation, no menu read.
        SetFocus(107, @"list");
        [c activate:finder];
        Settle(c, 107, 1);
        DrainFocus(c);
        if ([c plainRegistered]) return 120;
        NSUInteger scans = Scans(c, 107), registrations = plainRegistrations;
        if (FocusTo(107, @"rename") == 0) { fprintf(stderr, "no focus change reaches Flycut\n"); return 121; }
        DrainFocus(c);
        if (![c plainRegistered]) { fprintf(stderr, "renaming: the hotkey did not come back\n"); return 122; }
        FocusTo(107, @"list");
        DrainFocus(c);
        if ([c plainRegistered]) { fprintf(stderr, "back in the file list: the hotkey stayed\n"); return 123; }
        FocusTo(107, @"rename");
        DrainFocus(c);
        FocusTo(107, @"search");  // from one text field to another: nothing to change
        DrainFocus(c);
        if (![c plainRegistered] || plainRegistrations != registrations + 2) {
            fprintf(stderr, "%lu registrations for two moves into text\n", (unsigned long)(plainRegistrations - registrations));
            return 124;
        }
        // Another window comes forward inside the app: its focus is read too.
        SetFocus(107, @"icons");
        if (Deliver(107, kAXFocusedWindowChangedNotification) == 0) { fprintf(stderr, "a window change does not reach Flycut\n"); return 125; }
        DrainFocus(c);
        if ([c plainRegistered]) { fprintf(stderr, "another window's file list: the hotkey stayed\n"); return 126; }
        if (Scans(c, 107) != scans) { fprintf(stderr, "a focus change read the menus again\n"); return 127; }
        return 0;
    }
    if ([mode isEqual:@"focus-no-command"]) {
        // Terminal has no command on the keys: Flycut's paste wherever the focus is, and its
        // focus is never followed. Neither is Flycut's own.
        SetFocus(102, @"list");
        [c activate:terminal];
        Settle(c, 102, 2);
        DrainFocus(c);
        if (![c plainRegistered]) return 130;
        FocusTo(102, @"rename");
        FocusTo(102, @"list");
        DrainFocus(c);
        if (![c plainRegistered]) return 131;
        [c activate:flycut];
        Spin(0.2);
        DrainFocus(c);
        if (![c plainRegistered]) return 132;
        if (observersMade != 0 || [axRegistrations count] != 0 || [askedRead count] != 0) {
            fprintf(stderr, "the focus of an app without the command was followed\n");
            return 133;
        }
        return 0;
    }
    if ([mode isEqual:@"focus-kinds"] || [mode isEqual:@"focus-attributes"]) {
        SetFocus(107, @"list");
        [c activate:finder];
        Settle(c, 107, 1);
        DrainFocus(c);
        NSArray *kinds = FocusKinds();
        for (NSUInteger round = 0; round < 2; round++) {
            for (NSArray *kind in kinds) {
                // From an element of the other kind, so that each row changes the decision.
                FocusTo(107, [kind[4] boolValue] ? @"list" : @"rename");
                DrainFocus(c);
                if (FocusTo(107, kind[0]) == 0) { fprintf(stderr, "no focus change reaches Flycut\n"); return 140; }
                DrainFocus(c);
                if ([c plainRegistered] != [kind[4] boolValue]) {
                    fprintf(stderr, "%s in focus: registered %d\n", [kind[0] UTF8String], [c plainRegistered]);
                    return 141;
                }
            }
        }
        FocusTo(107, @"rename");
        DrainFocus(c);
        FocusTo(107, nil);  // nothing has the focus
        DrainFocus(c);
        if ([c plainRegistered]) { fprintf(stderr, "nothing in focus: the hotkey stayed\n"); return 142; }
        if (focusReadOnMain) { fprintf(stderr, "the focus was read on the main thread\n"); return 143; }
        if (registeredOffMain || observerOffMain) return 144;
        if ([mode isEqual:@"focus-attributes"]) {
            // The kind of element only: its role and subrole, and whether its value can be set,
            // asked only of text roles. No value, title or other text, of no element.
            NSSet *read = [NSSet setWithObjects:(NSString *)kAXFocusedUIElementAttribute, (NSString *)kAXRoleAttribute,
                           (NSString *)kAXSubroleAttribute, nil];
            if ([askedRead count] == 0 || !SetsOnlyAllowed(askedRead, read)) {
                fprintf(stderr, "read %s\n", [[[NSSet setWithArray:askedRead] description] UTF8String]);
                return 145;
            }
            if (!SetsOnlyAllowed(askedSettable, [NSSet setWithObject:(NSString *)kAXValueAttribute]) || unexpectedAsks != 0) {
                fprintf(stderr, "asked whether %s can be set; %lu unexpected\n", [[[NSSet setWithArray:askedSettable] description] UTF8String],
                        (unsigned long)unexpectedAsks);
                return 146;
            }
            // Whether the value can be set: asked of every element but a password field (its
            // subrole rules it out first) and one that answered nothing. The role: asked only of
            // an element whose value can be set.
            NSMutableSet *settableWanted = [NSMutableSet set], *roleWanted = [NSMutableSet set];
            for (NSArray *kind in kinds) {
                NSArray *expected = ExpectedRequests(kind);
                if ([expected count] >= 2) [settableWanted addObject:kind[0]];
                if ([expected count] == 3) [roleWanted addObject:kind[0]];
            }
            if (![settableAskedFor isEqual:settableWanted]) {
                fprintf(stderr, "asked whether the value can be set of %s\n", [[[[settableAskedFor allObjects] sortedArrayUsingSelector:@selector(compare:)]
                                                                                componentsJoinedByString:@" "] UTF8String]);
                return 147;
            }
            if (![roleAskedFor isEqual:roleWanted]) {
                fprintf(stderr, "asked for the role of %s\n", [[[[roleAskedFor allObjects] sortedArrayUsingSelector:@selector(compare:)]
                                                                 componentsJoinedByString:@" "] UTF8String]);
                return 149;
            }
            // Each request waits at most 0.1 s for the app.
            if (messagingTimeouts == 0 || wrongTimeout >= 0) { fprintf(stderr, "%lu timeouts, wrong %.2f\n", (unsigned long)messagingTimeouts, wrongTimeout); return 148; }
        }
        return 0;
    }
    if ([mode isEqual:@"focus-lifecycle"]) {
        SetFocus(107, @"rename");
        [c activate:finder];
        Settle(c, 107, 1);
        DrainFocus(c);
        if (![c plainRegistered] || !Watched(107)) return 150;
        AXObserverRef first = (AXObserverRef)[[Delivering(107, kAXFocusedUIElementChangedNotification) firstObject][0] pointerValue];
        CFRunLoopSourceRef firstSource = (CFRunLoopSourceRef)observerSources[[NSValue valueWithPointer:first]];
        AXObserverCallback callback = (AXObserverCallback)[observerCallbacks[[NSValue valueWithPointer:first]] pointerValue];
        void *refcon = [[Delivering(107, kAXFocusedUIElementChangedNotification) firstObject][3] pointerValue];
        // TextEdit comes forward with its read-only text in focus: the Finder is no longer followed.
        SetFocus(101, @"read-only");
        [c activate:textEdit];
        Settle(c, 101, 1);
        DrainFocus(c);
        if (Registered(107) != 0) { fprintf(stderr, "the Finder's focus is still followed\n"); return 151; }
        if (CFRunLoopContainsSource(CFRunLoopGetMain(), firstSource, kCFRunLoopCommonModes)) return 152;
        if (CFGetRetainCount(first) != 1) { fprintf(stderr, "the Finder's observer was not released\n"); return 153; }
        if ([c plainRegistered]) { fprintf(stderr, "TextEdit's read-only text: Flycut kept the keys\n"); return 154; }
        // A change the old observer still had on its way changes nothing.
        SetFocus(107, @"rename");
        callback(first, KindElement(@"rename"), kAXFocusedUIElementChangedNotification, refcon);
        DrainFocus(c);
        if ([c plainRegistered] || FocusReads(107) != 1) { fprintf(stderr, "a late change of the Finder's focus was read\n"); return 155; }
        // Back to the Finder: followed again, from a new read.
        [c activate:finder];
        Settle(c, 107, 2);
        DrainFocus(c);
        if (![c plainRegistered] || !Watched(107) || observersMade != 3 || FocusReads(107) != 2) {
            fprintf(stderr, "back in the Finder: registered %d, %lu observers, %lu reads\n", [c plainRegistered], (unsigned long)observersMade,
                    (unsigned long)FocusReads(107));
            return 156;
        }
        // The Finder quits: its observer goes with it.
        [c.center postNotificationName:NSWorkspaceDidTerminateApplicationNotification object:nil userInfo:@{NSWorkspaceApplicationKey: finder}];
        if (Registered(107) != 0) { fprintf(stderr, "a quit app's focus is still followed\n"); return 157; }
        // A cleared hotkey follows no focus; set again, the app in front is followed again.
        SetFocus(101, @"document");
        [c activate:textEdit];
        Settle(c, 101, 2);
        DrainFocus(c);
        if (![c plainRegistered] || !Watched(101)) return 158;
        NSUserDefaults *defaults = [NSUserDefaults standardUserDefaults];
        [defaults setObject:FlycutHotkeyValue(-1, 0) forKey:FlycutPlainPasteHotkeyKey];
        [c updatePlainPasteHotKeyRegistration];
        if ([c plainRegistered] || Registered(101) != 0) { fprintf(stderr, "a cleared hotkey still follows the focus\n"); return 159; }
        [defaults setObject:FlycutPlainPasteHotkeyDefault() forKey:FlycutPlainPasteHotkeyKey];
        [c updatePlainPasteHotKeyRegistration];
        DrainFocus(c);
        if (![c plainRegistered] || !Watched(101)) { fprintf(stderr, "the hotkey back: TextEdit's focus not followed\n"); return 160; }
        // Flycut quits: no focus followed, no hotkey taken afterwards.
        [c applicationWillTerminate:nil];
        if (Registered(101) != 0) { fprintf(stderr, "the focus is still followed after quitting\n"); return 161; }
        FocusTo(101, @"rename");
        DrainFocus(c);
        if ([c plainRegistered]) return 162;
        for (id observer in liveObservers)
            if (CFGetRetainCount((CFTypeRef)observer) != 1) { fprintf(stderr, "an observer was not released\n"); return 163; }
        return 0;
    }
    if ([mode isEqual:@"focus-stale"]) {
        // The Finder's first focus read hangs; TextEdit comes forward meanwhile. The Finder's
        // answer (a text field) must not take the keys from TextEdit's command.
        gatedPid = 107;
        SetFocus(107, @"rename");
        SetFocus(101, @"read-only");
        [c activate:finder];
        Settle(c, 107, 1);
        if (!WaitForFocusReads(107, 1)) { fprintf(stderr, "the Finder's focus was not read\n"); return 170; }
        [c activate:textEdit];
        Settle(c, 101, 1);
        if ([c plainRegistered]) return 171;
        NSUInteger registrations = plainRegistrations;
        OpenFocusGate();
        DrainFocus(c);
        if ([c plainRegistered] || plainRegistrations != registrations) { fprintf(stderr, "a stale focus read took the hotkey\n"); return 172; }
        if (FocusReads(101) != 1) return 173;
        return 0;
    }
    if ([mode isEqual:@"focus-coalesce"]) {
        // Changes while a read is under way cost one more read, which sees the last one.
        gatedPid = 107;
        SetFocus(107, @"list");
        [c activate:finder];
        Settle(c, 107, 1);
        if (!WaitForFocusReads(107, 1)) return 180;
        NSArray *moves = @[@"rename", @"list", @"rename", @"document", @"list", @"search"];
        for (NSString *kind in moves) if (FocusTo(107, kind) == 0) return 181;
        OpenFocusGate();
        DrainFocus(c);
        if (FocusReads(107) != 2) { fprintf(stderr, "%lu focus reads for %lu changes during one\n", (unsigned long)FocusReads(107), (unsigned long)[moves count]); return 182; }
        if (![c plainRegistered]) { fprintf(stderr, "the last focus (a search field) did not take the hotkey\n"); return 183; }
        return 0;
    }
    if ([mode isEqual:@"focus-unsupported"]) {
        // An app whose focus cannot be followed keeps its own command, also in a text field;
        // Flycut says so once per activation, by bundle identifier and error only.
        @synchronized (focusOf) { [notificationsUnsupported addObject:@108]; [observerFails addObject:@109]; }
        SetFocus(108, @"rename");
        SetFocus(109, @"rename");
        [c activate:noFocus];
        Settle(c, 108, 1);
        DrainFocus(c);
        [c updatePlainPasteHotKeyRegistration];  // asked again: no new attempt, no second line
        if ([c plainRegistered]) { fprintf(stderr, "an app whose focus cannot be followed lost its command\n"); return 190; }
        if (FocusReads(108) != 0 || Registered(108) != 0) return 191;
        for (id observer in liveObservers)
            if (CFGetRetainCount((CFTypeRef)observer) != 1) { fprintf(stderr, "a failed observer was not released\n"); return 192; }
        [c activate:noObserver];
        Settle(c, 109, 1);
        DrainFocus(c);
        if ([c plainRegistered] || FocusReads(109) != 0) return 193;
        // The Finder's focus can be followed: its rename field takes the paste.
        SetFocus(107, @"rename");
        [c activate:finder];
        Settle(c, 107, 1);
        DrainFocus(c);
        if (![c plainRegistered]) return 194;
        return 0;
    }
    if ([mode isEqual:@"focus-read-fails"]) {
        SetFocus(107, @"rename");
        [c activate:finder];
        Settle(c, 107, 1);
        DrainFocus(c);
        if (![c plainRegistered]) return 200;
        // The Finder does not answer this time: the keys go back to its command.
        @synchronized (focusOf) { [focusReadFails addObject:@107]; }
        FocusTo(107, @"rename");
        DrainFocus(c);
        if ([c plainRegistered]) { fprintf(stderr, "a failed focus read kept the hotkey\n"); return 201; }
        @synchronized (focusOf) { [focusReadFails removeObject:@107]; }
        FocusTo(107, @"rename");
        DrainFocus(c);
        if (![c plainRegistered]) return 202;
        return 0;
    }
    // The order of the requests to the focused element (FlycutFocusedText.h): its role comes
    // last, and only for a value that can be set.
    if ([mode isEqual:@"focus-order-settable"]) {
        // Text one can type in, and other elements whose value can be set: subrole, whether
        // the value can be set, then the role.
        return CheckFocusOrder(c, finder, @[@"rename", @"search", @"document", @"combo", @"web-editable", @"web-input",
                                            @"contenteditable", @"group", @"slider", @"no-role", @"odd-role",
                                            @"role-unreadable"], 230);
    }
    if ([mode isEqual:@"focus-order-not-settable"]) {
        // A browser's page view (AXScrollArea), lists, read-only text, buttons, and an element
        // that does not answer: their role is never asked.
        return CheckFocusOrder(c, finder, @[@"web-view", @"list", @"icons", @"read-only", @"read-only-field", @"web-page",
                                            @"button", @"static", @"settable-unknown", @"unreadable"], 240);
    }
    if ([mode isEqual:@"focus-order-password"]) {
        // A password field is ruled out by its subrole: neither asked whether its value can be
        // set nor for its role.
        return CheckFocusOrder(c, finder, @[@"secure", @"web-secure"], 250);
    }
    if ([mode isEqual:@"focus-app-element"]) {
        // Of the application element, only its focused element is asked, whatever has the
        // focus: never its role (that too can switch on a browser's accessibility support).
        SetFocus(107, @"list");
        [c activate:finder];
        Settle(c, 107, 1);
        DrainFocus(c);
        for (NSArray *kind in FocusKinds()) {
            if (FocusTo(107, kind[0]) == 0) return 17;
            DrainFocus(c);
        }
        if (FocusReads(107) < [FocusKinds() count]) return 18;
        FocusTo(107, nil);
        DrainFocus(c);
        NSSet *asked = nil;
        @synchronized (focusOf) { asked = [[appAsked copy] autorelease]; }
        if (![asked isEqual:[NSSet setWithObject:(NSString *)kAXFocusedUIElementAttribute]]) {
            fprintf(stderr, "the application element was asked %s\n", [[[[asked allObjects] sortedArrayUsingSelector:@selector(compare:)]
                                                                         componentsJoinedByString:@" "] UTF8String]);
            return 19;
        }
        return 0;
    }
    if ([mode isEqual:@"focus-other-app-quits"]) {
        // Another app quits in the background while the Finder's rename field is followed: the
        // Finder's focus is still followed.
        SetFocus(107, @"rename");
        [c activate:finder];
        Settle(c, 107, 1);
        DrainFocus(c);
        if (![c plainRegistered] || !Watched(107)) return 195;
        [c.center postNotificationName:NSWorkspaceDidTerminateApplicationNotification object:nil userInfo:@{NSWorkspaceApplicationKey: terminal}];
        DrainFocus(c);
        if (!Watched(107)) { fprintf(stderr, "another app quit: the Finder's focus is no longer followed\n"); return 196; }
        if (![c plainRegistered]) return 197;
        FocusTo(107, @"list");
        DrainFocus(c);
        if ([c plainRegistered]) { fprintf(stderr, "another app quit: the file list did not get the Finder's command back\n"); return 198; }
        FocusTo(107, @"rename");
        DrainFocus(c);
        if (![c plainRegistered]) return 199;
        return 0;
    }
    if ([mode isEqual:@"focus-not-usable"]) {
        // The menus of the Finder and TextEdit are known; then the hotkey stops being usable:
        // no focus is followed, also not of an app with the command that comes forward.
        SetFocus(101, @"document");
        [c activate:textEdit];
        Settle(c, 101, 1);
        DrainFocus(c);
        SetFocus(107, @"rename");
        [c activate:finder];
        Settle(c, 107, 1);
        DrainFocus(c);
        if (![c plainRegistered] || !Watched(107)) return 184;
        // The Main Hotkey takes the plain-text hotkey's keys.
        NSUserDefaults *defaults = [NSUserDefaults standardUserDefaults];
        [defaults setObject:FlycutPlainPasteHotkeyDefault() forKey:FlycutMainHotkeyKey];
        [c updatePlainPasteHotKeyRegistration];
        if ([c plainRegistered]) return 185;
        if (Registered(107) != 0) { fprintf(stderr, "the Main Hotkey on the same keys: the Finder's focus is still followed\n"); return 186; }
        NSUInteger made = observersMade;
        [c activate:textEdit];
        Settle(c, 101, 1);
        DrainFocus(c);
        if ([c plainRegistered] || Registered(101) != 0 || observersMade != made) {
            fprintf(stderr, "the Main Hotkey on the same keys: TextEdit's focus followed\n");
            return 187;
        }
        [defaults setObject:FlycutBezelHotkeyDefault() forKey:FlycutMainHotkeyKey];
        [c updatePlainPasteHotKeyRegistration];
        Settle(c, 101, 2);
        DrainFocus(c);
        if (![c plainRegistered] || !Watched(101)) return 188;
        // Accessibility taken away: at the next activation no focus is followed.
        c.untrusted = YES;
        made = observersMade;
        NSUInteger reads = FocusReads(107);
        [c activate:finder];
        Spin(0.2);
        DrainFocus(c);
        if ([c plainRegistered] || Registered(107) != 0 || Registered(101) != 0 || observersMade != made || FocusReads(107) != reads) {
            fprintf(stderr, "without Accessibility: a focus followed\n");
            return 189;
        }
        return 0;
    }
    if ([mode isEqual:@"focus-switch-starts-without-text"]) {
        // The Finder's rename field took the hotkey; TextEdit (its own command, menus known)
        // comes forward while its first focus read hangs: until that read is back, TextEdit's
        // command has the keys, and nothing is carried over from the Finder.
        SetFocus(107, @"rename");
        [c activate:finder];
        Settle(c, 107, 1);
        DrainFocus(c);
        if (![c plainRegistered]) return 134;
        SetFocus(101, @"read-only");
        [c activate:textEdit];
        Settle(c, 101, 1);
        DrainFocus(c);
        [c activate:finder];
        Settle(c, 107, 2);
        DrainFocus(c);
        if (![c plainRegistered]) return 135;
        gatedPid = 101;
        NSUInteger before = FocusReads(101);
        [c activate:textEdit];
        if (!WaitForFocusReads(101, before + 1)) { fprintf(stderr, "TextEdit's focus was not read\n"); return 136; }
        Spin(0.05);
        BOOL heldMeanwhile = [c plainRegistered];
        OpenFocusGate();
        DrainFocus(c);
        if (heldMeanwhile) { fprintf(stderr, "while TextEdit's first read was out, Flycut held the keys from the Finder's rename field\n"); return 137; }
        if ([c plainRegistered]) return 138;
        return 0;
    }
    if ([mode isEqual:@"focus-read-releases-app-element"]) {
        // Each read retains the application element for its way to the queue and releases it.
        SetFocus(107, @"list");
        [c activate:finder];
        Settle(c, 107, 1);
        DrainFocus(c);
        Ivar ivar = class_getInstanceVariable([AppController class], "focusApplication");
        if (ivar == NULL) return 76;
        CFTypeRef application = *(CFTypeRef *)((char *)c + ivar_getOffset(ivar));
        if (application == NULL) { fprintf(stderr, "no application element followed\n"); return 77; }
        CFIndex first = CFGetRetainCount(application);
        for (int i = 0; i < 20; i++) { FocusTo(107, (i % 2) ? @"list" : @"rename"); DrainFocus(c); }
        if (FocusReads(107) < 21) return 78;
        if (CFGetRetainCount(application) != first) {
            fprintf(stderr, "reads keep the application element: %ld -> %ld\n", (long)first, (long)CFGetRetainCount(application));
            return 79;
        }
        return 0;
    }
    if ([mode isEqual:@"busy-at-activation"]) {
        // An app that is still busy right after it came forward, as one that has just started
        // can be: the first read of its menus gets no answer in time, the next one finds its own
        // command on the keys. A key press after that, in a file list, goes to the app.
        SetFocus(111, @"list");
        @synchronized (c) { c.failuresLeft[@111] = @1; }
        [c activate:busy];
        SpinUntil(^BOOL { return Scans(c, 111) >= 2; }, 5.0);
        Settle(c, 111, 2);
        DrainFocus(c);
        if ([c plainRegistered]) { fprintf(stderr, "after a first read without an answer, Flycut kept the keys of the app's own command\n"); return 203; }
        if (Scans(c, 111) != 2) { fprintf(stderr, "%lu reads of the app's menus\n", (unsigned long)Scans(c, 111)); return 204; }
        if (!Watched(111)) { fprintf(stderr, "the app's focus is not followed\n"); return 205; }
        // Text in focus takes the hotkey, as in any app with the command.
        FocusTo(111, @"rename");
        DrainFocus(c);
        if (![c plainRegistered]) return 206;
        return 0;
    }
    if ([mode isEqual:@"menu-read-retries"]) {
        c.retryScale = 0.05;
        // Menus that never answer in time: read again four times, 0.25, 0.5, 1 and 2 s after
        // each read without an answer; then Flycut keeps its hotkey while the app stays in front.
        [c activate:noAnswer];
        SpinUntil(^BOOL { return Scans(c, 113) >= 5; }, 5.0);
        Spin(0.5);
        if (Scans(c, 113) != 5) { fprintf(stderr, "%lu reads of menus that never answer\n", (unsigned long)Scans(c, 113)); return 207; }
        NSArray *delays = nil;
        @synchronized (c) { delays = [[c.retryDelays copy] autorelease]; }
        if (![delays isEqual:@[@0.25, @0.5, @1.0, @2.0]]) { fprintf(stderr, "waits %s\n", [[delays description] UTF8String]); return 208; }
        if (![c plainRegistered] || plainUnregistrations != 0) return 209;
        // Each activation of the app reads again from the start.
        [c activate:terminal];
        Settle(c, 102, 2);
        [c activate:noAnswer];
        SpinUntil(^BOOL { return Scans(c, 113) >= 10; }, 5.0);
        Spin(0.5);
        if (Scans(c, 113) != 10) { fprintf(stderr, "%lu reads after the second activation\n", (unsigned long)Scans(c, 113)); return 210; }
        // A read cut short before the command, in which a request ran into the timeout, is read
        // again as well.
        [c activate:busyCut];
        SpinUntil(^BOOL { return Scans(c, 116) >= 5; }, 5.0);
        Spin(0.5);
        if (Scans(c, 116) != 5 || ![c plainRegistered]) { fprintf(stderr, "%lu reads of menus cut short\n", (unsigned long)Scans(c, 116)); return 211; }
        // Nothing is read again once the command was found, also in a read cut short ...
        NSUInteger asked = [c retriesAsked];
        [c activate:cutWithCommand];
        Settle(c, 112, 1);
        Spin(0.5);
        if (Scans(c, 112) != 1 || [c retriesAsked] != asked || [c plainRegistered]) {
            fprintf(stderr, "a read cut short after the command: %lu reads\n", (unsigned long)Scans(c, 112));
            return 212;
        }
        // ... or while the last complete read of the same process stays.
        [c activate:textEdit];
        Settle(c, 101, 1);
        [c activate:terminal];
        Settle(c, 102, 3);
        @synchronized (c) { [c.failing addObject:@101]; }
        [c activate:textEdit];
        Settle(c, 101, 2);
        Spin(0.5);
        if (Scans(c, 101) != 2 || [c retriesAsked] != asked || [c plainRegistered]) {
            fprintf(stderr, "a failed read beside a complete one: %lu reads\n", (unsigned long)Scans(c, 101));
            return 213;
        }
        // Also when that complete read found no command (Terminal).
        NSUInteger terminalReads = Scans(c, 102);
        @synchronized (c) { [c.failing addObject:@102]; }
        [c activate:terminal];
        Settle(c, 102, terminalReads + 1);
        Spin(0.5);
        if (Scans(c, 102) != terminalReads + 1 || [c retriesAsked] != asked || ![c plainRegistered]) {
            fprintf(stderr, "a failed read beside a complete one without the command: %lu reads\n", (unsigned long)Scans(c, 102));
            return 214;
        }
        return 0;
    }
    if ([mode isEqual:@"menu-read-retry-ends"]) {
        // A read without an answer that comes back after another app came forward reads nothing
        // again.
        @synchronized (c) { c.failuresLeft[@105] = @1; }
        [c activate:slow];
        for (int i = 0; i < 100 && Scans(c, 105) == 0; i++) Spin(0.01);
        if (Scans(c, 105) != 1) return 215;
        [c activate:terminal];
        [c.gate lock]; c.gateOpen = YES; [c.gate broadcast]; [c.gate unlock];
        Settle(c, 102, 2);
        Spin(1.0);
        if (Scans(c, 105) != 1 || Scans(c, 102) != 2 || [c retriesAsked] != 0) {
            fprintf(stderr, "a late read: %lu reads, %lu next reads asked\n", (unsigned long)Scans(c, 105), (unsigned long)[c retriesAsked]);
            return 216;
        }
        // Another app that comes forward before the next read: neither app is read for it.
        c.retryScale = 8.0;  // the next read 2 s after the failed one
        [c activate:noAnswer];
        SpinUntil(^BOOL { return [c retriesAsked] > 0; }, 5.0);
        if ([c retriesAsked] != 1) return 217;
        [c activate:terminal];
        Settle(c, 102, 3);
        Spin(2.5);
        if (Scans(c, 113) != 1 || Scans(c, 102) != 3) {
            fprintf(stderr, "after the switch: %lu reads of the app before, %lu of the app in front\n", (unsigned long)Scans(c, 113), (unsigned long)Scans(c, 102));
            return 218;
        }
        // The hotkey cleared before the next read: no menus are read while it is not wanted, and
        // the app in front is read at once when it is wanted again.
        c.retryScale = 4.0;  // the next read 1 s after the failed one
        [c activate:noAnswer];
        SpinUntil(^BOOL { return [c retriesAsked] >= 2; }, 5.0);
        if ([c retriesAsked] != 2 || Scans(c, 113) != 2) return 219;
        NSUserDefaults *defaults = [NSUserDefaults standardUserDefaults];
        [defaults setObject:FlycutHotkeyValue(-1, 0) forKey:FlycutPlainPasteHotkeyKey];
        [c updatePlainPasteHotKeyRegistration];
        Spin(1.5);
        if (Scans(c, 113) != 2) { fprintf(stderr, "menus read again for a cleared hotkey\n"); return 220; }
        [defaults setObject:FlycutPlainPasteHotkeyDefault() forKey:FlycutPlainPasteHotkeyKey];
        [c updatePlainPasteHotKeyRegistration];
        Settle(c, 113, 3);
        if (Scans(c, 113) != 3) { fprintf(stderr, "the hotkey back: %lu reads\n", (unsigned long)Scans(c, 113)); return 221; }
        return 0;
    }
    if ([mode isEqual:@"no-menu-bar"]) {
        // An app that answers at once that it has no menu bar (the login window): a new read
        // would answer the same, so there is none.
        c.retryScale = 0.05;  // next reads, if any, within 0.2 s
        [c activate:failing];
        Settle(c, 103, 1);
        Spin(0.5);
        if (Scans(c, 103) != 1 || [c retriesAsked] != 0) {
            fprintf(stderr, "%lu reads of an app without a menu bar\n", (unsigned long)Scans(c, 103));
            return 222;
        }
        if (![c plainRegistered]) return 223;
        return 0;
    }
    if ([mode isEqual:@"limit-cut"]) {
        // Menus cut short by the element limit, every answer in time: a new read would be cut
        // short the same way, so there is none.
        c.retryScale = 0.05;
        [c activate:endless];
        Settle(c, 115, 1);
        Spin(0.5);
        if (Scans(c, 115) != 1 || [c retriesAsked] != 0 || ![c plainRegistered]) {
            fprintf(stderr, "%lu reads of menus cut short by the element limit\n", (unsigned long)Scans(c, 115));
            return 224;
        }
        return 0;
    }
    if ([mode isEqual:@"budget-cut"]) {
        // The same for menus cut short by the time budget because they are large: the app
        // answered every request in time.
        c.retryScale = 0.05;
        [c activate:cut];
        Settle(c, 106, 1);
        Spin(0.5);
        if (Scans(c, 106) != 1 || [c retriesAsked] != 0 || ![c plainRegistered]) {
            fprintf(stderr, "%lu reads of menus cut short by the time budget\n", (unsigned long)Scans(c, 106));
            return 225;
        }
        return 0;
    }
    if ([mode isEqual:@"switch-stops-walk"]) {
        // The first read of the app finds its command.
        [c activate:longWalk];
        Settle(c, 114, 1);
        if ([c plainRegistered]) return 165;
        [c activate:terminal];
        Settle(c, 102, 1);
        // This time its menus take long to walk, and TextEdit comes forward meanwhile: the walk
        // stops, so that TextEdit's first read need not wait for it.
        @synchronized (c) { [c.longWalks addObject:@114]; }
        [c activate:longWalk];
        if (!SpinUntil(^BOOL { return Scans(c, 114) >= 2; }, 5.0)) return 166;
        [c activate:textEdit];
        if (!SpinUntil(^BOOL { return Scans(c, 101) >= 1; }, 2.0)) {
            fprintf(stderr, "the next app's first read waited for the walk of the app before\n");
            return 167;
        }
        DrainMenuReads(c);
        if (c.stoppedWalks != 1) return 168;
        if ([c plainRegistered]) return 169;  // TextEdit's own command
        // The stopped walk replaced nothing: the app's complete read stays.
        NSDictionary *kept = [[c valueForKey:@"menuShortcutCache"] objectForKey:@"114 org.example.long-walk -"];
        if (![kept[@"complete"] boolValue] || ![kept[@"shortcuts"] containsObject:V(3)]) {
            fprintf(stderr, "the app's complete read became %s\n", [[kept description] UTF8String]);
            return 174;
        }
        return 0;
    }
    if ([mode isEqual:@"front-quits"]) {
        // The app in front quits while its menus are still to be read again: nothing more is
        // read of it.
        c.retryScale = 4.0;  // the next read 1 s after the failed one
        [c activate:noAnswer];
        SpinUntil(^BOOL { return [c retriesAsked] >= 1; }, 5.0);
        if ([c retriesAsked] != 1 || Scans(c, 113) != 1) return 226;
        [c.center postNotificationName:NSWorkspaceDidTerminateApplicationNotification object:nil
                              userInfo:@{NSWorkspaceApplicationKey: noAnswer}];
        Spin(1.5);
        if (Scans(c, 113) != 1) { fprintf(stderr, "%lu reads of an app that quit\n", (unsigned long)Scans(c, 113)); return 227; }
        // A read under way when the app quits asks for no next read once it is back.
        @synchronized (c) { c.failuresLeft[@105] = @1; }
        [c activate:slow];
        if (!SpinUntil(^BOOL { return Scans(c, 105) >= 1; }, 5.0)) return 228;
        [c.center postNotificationName:NSWorkspaceDidTerminateApplicationNotification object:nil
                              userInfo:@{NSWorkspaceApplicationKey: slow}];
        [c.gate lock]; c.gateOpen = YES; [c.gate broadcast]; [c.gate unlock];
        DrainMenuReads(c);
        if ([c retriesAsked] != 1 || Scans(c, 105) != 1) {
            fprintf(stderr, "a read back after its app quit: %lu next reads asked\n", (unsigned long)[c retriesAsked]);
            return 229;
        }
        // Another app quitting ends nothing: the app in front is read again as before.
        [c activate:noAnswer];
        SpinUntil(^BOOL { return [c retriesAsked] >= 2; }, 5.0);
        [c.center postNotificationName:NSWorkspaceDidTerminateApplicationNotification object:nil
                              userInfo:@{NSWorkspaceApplicationKey: terminal}];
        if (!SpinUntil(^BOOL { return Scans(c, 113) >= 3; }, 5.0)) { fprintf(stderr, "another app quitting ended the next reads\n"); return 164; }
        return 0;
    }
    return 4;
} }
'''


def method_body(source: str, signature: str) -> str:
    match = re.search(re.escape(signature) + r"\s*\{", source)
    assert match is not None, signature
    start = match.start()
    depth, i = 0, source.index("{", start)
    while True:
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[start:i + 1]
        i += 1


def menu_section(source: str) -> str:
    start = source.index('#pragma mark - Plain-text hotkey and the apps\' own menus')
    end = source.index('#pragma mark', start + 10)
    return source[start:end]


FOCUS_MARK = '#pragma mark - Plain-text hotkey and the focused element'


def focus_section(source: str) -> str:
    start = source.index(FOCUS_MARK)
    end = source.index('#pragma mark', start + 10)
    return source[start:end]


class MenuShortcutYieldRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary = build_fixture(FIXTURE, 'MenuYieldFixture', extra_flags=(
            '-DNSBeep=FCTestNSBeep', '-DTISCopyCurrentKeyboardLayoutInputSource=FCTestKeyboardLayout',
            '-DTISCopyCurrentKeyboardInputSource=FCTestKeyboardLayout',
            *(f'-D{name}={fake}' for name, fake in AX_REDIRECTS.items())))
        cls.temp = tempfile.TemporaryDirectory(prefix='flycut-menu-policy-')
        source = pathlib.Path(cls.temp.name) / 'Policy.m'
        source.write_text(POLICY_FIXTURE)
        cls.policy = pathlib.Path(cls.temp.name) / 'Policy'
        build = subprocess.run(['/usr/bin/xcrun', 'clang', '-fno-objc-arc', '-fobjc-weak', '-fblocks', '-fmodules',
                                '-mmacosx-version-min=13.5', '-arch', 'arm64', '-I', str(ROOT),
                                '-DAXUIElementSetMessagingTimeout=FCTestSetMessagingTimeout',
                                '-DAXUIElementCopyMultipleAttributeValues=FCTestCopyMultipleAttributeValues', str(source),
                                '-framework', 'AppKit', '-framework', 'ApplicationServices', '-framework', 'Carbon',
                                '-o', str(cls.policy)],
                               cwd=ROOT, text=True, capture_output=True, timeout=240)
        if build.returncode:
            raise AssertionError(build.stdout + build.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def check(self, mode):
        run = run_fixture(self.binary, mode)
        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, output)
        self.assertIn(f'{DONE} {mode}', run.stderr.splitlines(), output)
        self.assertNotIn(TITLE, output)
        return output

    def check_policy(self, mode):
        run = subprocess.run([str(self.policy), mode], cwd=ROOT, text=True, capture_output=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn(f'{DONE} {mode}', run.stderr.splitlines(), run.stdout + run.stderr)
        self.assertNotIn(TITLE, run.stdout + run.stderr)

    # The decision.
    def test_ax_modifier_encoding(self):
        self.check_policy('modifiers')

    def test_menu_key_equivalents_match_only_the_exact_combination(self):
        self.check_policy('encodings')

    def test_apps_with_paste_and_match_style_keep_their_command(self):
        self.check_policy('apps')

    def test_no_yield_for_flycut_or_unread_menus(self):
        self.check_policy('decision')

    # The menu read.
    def test_the_scan_collects_every_key_equivalent(self):
        self.check_policy('scan')

    def test_the_scan_asks_only_for_key_equivalent_attributes(self):
        self.check_policy('attributes')

    def test_the_scan_stops_at_its_time_budget_and_keeps_flycuts_hotkey(self):
        self.check_policy('budget')

    def test_a_match_read_before_the_budget_ran_out_counts(self):
        self.check_policy('budget-after-match')

    def test_the_scan_stops_at_its_element_limit(self):
        self.check_policy('limit')

    def test_a_failed_read_keeps_flycuts_hotkey(self):
        self.check_policy('fail')

    def test_the_scan_stops_when_told_to(self):
        self.check_policy('stop')

    def test_the_scan_says_whether_a_request_ran_into_the_timeout(self):
        self.check_policy('timed-out')

    def test_the_ax_reader_maps_a_missing_attribute_to_null(self):
        self.check_policy('ax-reader')

    def test_only_key_equivalent_attributes_appear_in_the_source(self):
        header = (ROOT / 'FlycutMenuShortcuts.h').read_text()
        section = menu_section((ROOT / 'AppController.m').read_text())
        for name, text in (('FlycutMenuShortcuts.h', header), ('AppController.m menu section', section)):
            self.assertLessEqual(set(re.findall(r'\bkAX\w*Attribute\b', text)), ALLOWED_ATTRIBUTES, name)
            self.assertEqual(re.findall(r'["\']AX[A-Z]\w*["\']', text), [], name)
            for call in ('AXUIElementCopyAttributeNames', 'AXUIElementCopyAttributeValue(', 'AXUIElementCopyParameterizedAttributeValue',
                         'kAXTitleAttribute', 'kAXValueAttribute', 'kAXDescriptionAttribute', 'localizedName'):
                self.assertNotIn(call, text, name)
        reader = method_body(header, 'static inline NSArray *FlycutAXReadMenuValues(id element, NSArray *attributes, BOOL *timedOut)')
        self.assertIn('AXUIElementSetMessagingTimeout(', reader)
        self.assertIn('AXUIElementCopyMultipleAttributeValues(', reader)

    # Flycut's hotkey and the app in front.
    def test_the_hotkey_follows_the_app_in_front(self):
        self.check('yield')

    def test_the_bezel_hotkey_never_gives_way(self):
        self.check('bezel-never-yields')

    def test_a_failed_read_keeps_the_hotkey_and_logs_no_titles(self):
        output = self.check('failed-read')
        lines = [l for l in output.splitlines() if 'Menu shortcut check' in l]
        self.assertEqual(len(lines), 1, output)
        self.assertRegex(lines[0], r'Menu shortcut check for org\.example\.failing: menus not read '
                                   r'\(\d+ ms, 0 menu elements\); Flycut keeps its hotkey$')

    def test_menus_without_an_answer_at_first_are_read_again(self):
        # The live check's probe app, just started and still busy when Flycut asked: its own
        # command on the keys must get a key press in a file list all the same.
        output = self.check('busy-at-activation')
        lines = [l for l in output.splitlines() if 'Menu shortcut check' in l]
        self.assertEqual(len(lines), 2, output)
        self.assertRegex(lines[0], r'Menu shortcut check for org\.example\.busy-at-launch: menus not read '
                                   r'\(100 ms, 0 menu elements\); Flycut keeps its hotkey; next read in 250 ms$')
        self.assertRegex(lines[1], r'Menu shortcut check for org\.example\.busy-at-launch: read in full on try 2 '
                                   r'\(\d+ ms, 250 menu elements\)$')

    def test_menus_are_read_again_a_few_times_while_their_app_stays_in_front(self):
        output = self.check('menu-read-retries')
        failing = [l for l in output.splitlines() if 'Menu shortcut check for org.example.no-answer:' in l]
        self.assertEqual(len(failing), 10, output)
        for line, wait in zip(failing, ('; next read in 250 ms', '; next read in 500 ms', '; next read in 1000 ms',
                                        '; next read in 2000 ms', '') * 2):
            self.assertTrue(line.endswith('menus not read (100 ms, 0 menu elements); Flycut keeps its hotkey' + wait), line)

    def test_an_app_that_answers_it_has_no_menu_bar_is_read_once(self):
        output = self.check('no-menu-bar')
        lines = [l for l in output.splitlines() if 'Menu shortcut check' in l]
        self.assertEqual(len(lines), 1, output)
        self.assertTrue(lines[0].endswith('Menu shortcut check for org.example.failing: menus not read (1 ms, 0 menu elements); '
                                          'Flycut keeps its hotkey'), lines[0])

    def test_menus_cut_short_by_the_element_limit_are_read_once(self):
        output = self.check('limit-cut')
        lines = [l for l in output.splitlines() if 'Menu shortcut check' in l]
        self.assertEqual(len(lines), 1, output)
        self.assertTrue(lines[0].endswith('Menu shortcut check for org.example.endless-menus: cut short (300 ms, 4000 menu '
                                          'elements); Flycut keeps its hotkey'), lines[0])

    def test_large_menus_cut_short_by_the_time_budget_are_read_once(self):
        output = self.check('budget-cut')
        lines = [l for l in output.splitlines() if 'Menu shortcut check' in l]
        self.assertEqual(len(lines), 1, output)
        self.assertTrue(lines[0].endswith('Menu shortcut check for org.example.huge-menus: cut short (500 ms, 1200 menu '
                                          'elements); Flycut keeps its hotkey'), lines[0])

    def test_menus_are_read_again_only_for_the_app_still_in_front_and_while_the_hotkey_is_wanted(self):
        self.check('menu-read-retry-ends')

    def test_another_app_coming_forward_stops_a_menu_read(self):
        output = self.check('switch-stops-walk')
        self.assertNotIn('Menu shortcut check for org.example.long-walk', output)

    def test_nothing_more_is_read_of_an_app_in_front_that_quit(self):
        output = self.check('front-quits')
        slow = [l for l in output.splitlines() if 'Menu shortcut check for org.example.slow:' in l]
        self.assertEqual(len(slow), 1, output)
        self.assertTrue(slow[0].endswith('menus not read (100 ms, 0 menu elements); Flycut keeps its hotkey'), slow[0])

    def test_a_failed_or_cut_short_new_read_keeps_the_last_complete_one(self):
        output = self.check('failed-reread')
        lines = [l for l in output.splitlines() if 'Menu shortcut check for com.apple.TextEdit:' in l]
        self.assertEqual(len(lines), 2, output)
        # The app's command keeps the keys from the last complete read, unless editable text has
        # the focus or the clipboard holds plain text alone: the line says so for both.
        self.assertTrue(lines[0].endswith('Menu shortcut check for com.apple.TextEdit: menus not read (100 ms, 0 menu '
                                          'elements), the last complete read stays; the app\'s own command gets the key '
                                          'unless editable text has the focus or the clipboard holds plain text alone'),
                        lines[0])
        self.assertTrue(lines[1].endswith('Menu shortcut check for com.apple.TextEdit: cut short (500 ms, 900 menu '
                                          'elements), the last complete read stays; the app\'s own command gets the key '
                                          'unless editable text has the focus or the clipboard holds plain text alone'),
                        lines[1])

    def test_a_cut_short_read_without_the_command_keeps_the_hotkey(self):
        output = self.check('cut-short')
        self.assertRegex(output, r'Menu shortcut check for org\.example\.huge-menus: cut short '
                                 r'\(\d+ ms, 1200 menu elements\); Flycut keeps its hotkey')

    def test_flycut_in_front_keeps_the_hotkey_and_is_not_read(self):
        self.check('flycut-in-front')

    def test_without_accessibility_access_flycut_neither_reads_nor_takes_the_hotkey(self):
        self.check('untrusted')

    def test_no_menus_are_read_while_the_hotkey_is_not_wanted(self):
        self.check('not-wanted')

    def test_layouts_that_type_latin_letters_with_command_keep_the_apps_command(self):
        self.check('layouts')

    def test_every_look_at_the_keyboard_layout_releases_it(self):
        self.check('layout-released')

    def test_a_keyboard_layout_change_decides_again(self):
        self.check('layout-change')

    def test_the_layout_is_read_without_dead_key_processing(self):
        # UCKeyTranslate takes its options as a mask; kUCKeyTranslateNoDeadKeysBit is the
        # bit's number (0), which turns dead-key processing on. For the display action the
        # character comes out the same either way, so the source is checked.
        helper = method_body((ROOT / 'FlycutMenuShortcuts.h').read_text(),
                             'static inline NSString *FlycutMenuCharacterForKeyCode(NSInteger keyCode)')
        self.assertIn('kUCKeyTranslateNoDeadKeysMask', helper)
        self.assertNotIn('kUCKeyTranslateNoDeadKeysBit', helper)

    def test_the_hotkey_character_comes_from_the_command_layout(self):
        section = menu_section((ROOT / 'AppController.m').read_text())
        self.assertNotIn('SRCharacterForKeyCodeAndCocoaFlags', section)
        self.assertEqual(section.count('FlycutMenuCharacterForKeyCode(plain.code)'), 2)
        helper = method_body((ROOT / 'FlycutMenuShortcuts.h').read_text(),
                             'static inline NSString *FlycutMenuCharacterForKeyCode(NSInteger keyCode)')
        self.assertIn('TISCopyCurrentKeyboardLayoutInputSource()', helper)
        self.assertIn('(cmdKey >> 8) & 0xFF', helper)
        self.assertIn('CFRelease(source);', helper)

    def test_a_read_for_an_app_no_longer_in_front_changes_nothing(self):
        self.check('stale')

    def test_a_new_hotkey_is_checked_against_what_was_read(self):
        self.check('hotkey-change')

    def test_a_terminated_apps_menus_are_forgotten(self):
        self.check('terminated')

    def test_launch_watches_the_app_in_front(self):
        self.check('launch')

    def test_the_registration_is_the_one_place_that_yields(self):
        source = (ROOT / 'AppController.m').read_text()
        update = method_body(source, '- (void)updatePlainPasteHotKeyRegistration')
        self.assertIn('[self plainPasteHotkeyYieldsToFrontmostApplication:plain]', update)
        self.assertEqual(source.count('plainPasteHotkeyYieldsToFrontmostApplication:'), 3)  # declaration, definition, one call
        main = method_body(source, '- (IBAction)toggleMainHotKey:(id)sender')
        self.assertNotIn('Yields', main)
        launch = method_body(source, '- (void)applicationDidFinishLaunching:(NSNotification *)notification')
        self.assertIn('[self watchFrontmostApplicationMenus];', launch)
        scan = method_body(source, '- (NSDictionary *)scanMenuShortcutsOfProcess:(pid_t)pid until:(BOOL (^)(void))stopped')
        self.assertIn('FlycutScanMenuShortcuts(', scan)
        self.assertIn('kFlycutMenuScanElementLimit, stopped);', scan)
        self.assertIn('kFlycutMenuScanBudget', scan)
        self.assertIn('CFRelease(', scan)

    # The keyboard focus inside an app with its own command on the keys.
    def test_a_text_field_in_focus_takes_the_hotkey_from_the_apps_command(self):
        # The Finder's rename field: its Paste Item Exactly would put the clipboard into the
        # folder as a new file, and the field's text would stay.
        self.check('focus-text')

    def test_without_text_in_focus_the_app_keeps_its_command(self):
        self.check('focus-other')

    def test_plain_text_alone_on_the_clipboard_keeps_flycuts_hotkey(self):
        # Microsoft Word's document is no editable text to Accessibility, and its own command
        # on the keys refuses such a clipboard: Flycut's paste gives the same text there.
        self.check('plain-only-clipboard')

    def test_a_new_copy_of_the_same_kind_leaves_the_registration_alone(self):
        # Only a change between plain text alone and anything else decides the registration
        # again: formatted text after formatted text, or plain text after plain text, asks for
        # the clipboard's types once and nothing else, and logs nothing.
        output = self.check('clipboard-kind-unchanged')
        lines = output.splitlines()
        for kind in (0, 1):
            window = lines[lines.index(f'same kind {kind}: begin') + 1:lines.index(f'same kind {kind}: end')]
            self.assertEqual(window, [], output)

    def test_a_press_that_finds_a_new_copy_can_release_its_own_hotkey(self):
        # The press's catch-up poll can take the keys back for the app's command while the press
        # is handled; that press still ends as it would have, once.
        output = self.check('press-unregisters-itself')
        lines = output.splitlines()
        window = lines[lines.index('press: begin') + 1:lines.index('press: end')]
        self.assertEqual(len(window), 1, output)
        self.assertTrue(window[0].endswith('Paste as plain text: the clipboard holds no text'), window[0])

    def test_the_clipboard_is_checked_by_the_existing_poll_and_the_press_never_waits(self):
        source = (ROOT / 'AppController.m').read_text()
        poll = method_body(source, '-(void)pollPB:(NSTimer *)timer')
        # First in the poll: also while the list is open or clipboard tracking is paused.
        # The poll's one read of the clipboard generation is handed in.
        call = '[self plainPasteClipboardMayHaveChanged:pasteboardGeneration];'
        self.assertIn(call, poll)
        self.assertLess(poll.index('NSInteger pasteboardGeneration = [jcPasteboard changeCount];'), poll.index(call))
        self.assertLess(poll.index(call), poll.index('isMenuOpen'))
        self.assertEqual(source.count('[self plainPasteClipboardMayHaveChanged:'), 1)
        self.assertIn('- (void)plainPasteClipboardMayHaveChanged:(NSInteger)generation\n{', source)
        check = method_body(source, '- (void)plainPasteClipboardMayHaveChanged:(NSInteger)generation')
        self.assertNotIn('changeCount', check)
        self.assertIn('FlycutPlainPasteKindForItems(', check)
        self.assertIn('FlycutPlainPasteAsIs', check)
        self.assertIn('[self updatePlainPasteHotKeyRegistration];', check)
        for call in ('dataForType:', 'stringForType:', 'propertyListForType:', 'NSTimer', 'afterDelay', 'dispatch_after',
                     'sleep(', 'NSRunLoop', 'dispatch_async'):
            self.assertNotIn(call, check)
        update = method_body(source, '- (void)updatePlainPasteHotKeyRegistration')
        self.assertIn('clipboardHoldsPlainTextOnly', update)
        press = method_body(source, '- (void)hitPlainPasteHotKey:(SGHotKey *)hotKey')
        self.assertNotIn('clipboardHoldsPlainTextOnly', press)
        self.assertNotIn('plainPasteClipboardMayHaveChanged', press)

    def test_a_focus_change_inside_the_app_moves_the_hotkey(self):
        self.check('focus-flip')

    def test_an_app_without_the_command_gets_flycuts_paste_wherever_the_focus_is(self):
        self.check('focus-no-command')

    def test_without_accessibility_access_no_focus_is_followed(self):
        self.check('focus-untrusted')

    def test_which_focused_elements_take_flycuts_paste(self):
        # Editable text fields, text areas, combo boxes and web documents; never a password
        # field, read-only text, a list, a slider or an element of unknown kind.
        self.check('focus-kinds')

    def test_the_focus_read_asks_only_for_the_kind_of_element(self):
        self.check('focus-attributes')

    def test_the_focus_is_followed_only_while_its_app_is_in_front(self):
        self.check('focus-lifecycle')

    def test_a_focus_read_for_an_app_no_longer_in_front_changes_nothing(self):
        self.check('focus-stale')

    def test_focus_changes_during_a_read_cost_one_more_read(self):
        self.check('focus-coalesce')

    def test_an_app_whose_focus_cannot_be_followed_keeps_its_command(self):
        output = self.check('focus-unsupported')
        lines = [l for l in output.splitlines() if 'Focus check for' in l]
        self.assertEqual(len(lines), 2, output)
        self.assertRegex(lines[0], r'Focus check for org\.example\.no-focus-notifications: the focus cannot be followed '
                                   r'\(AX error -25207\); the app\'s own command gets the key unless the clipboard holds '
                                   r'plain text alone$')
        self.assertRegex(lines[1], r'Focus check for org\.example\.no-observer: the focus cannot be followed '
                                   r'\(AX error -25204\); the app\'s own command gets the key unless the clipboard holds '
                                   r'plain text alone$')

    def test_the_role_is_asked_last_and_only_of_a_value_that_can_be_set(self):
        # A browser may switch on its accessibility support (more CPU and memory, for as long as
        # it runs) when asked for the role of its page view; asking for the subrole or whether
        # the value can be set does not. So the role is asked last, after both.
        self.check('focus-order-settable')

    def test_an_element_whose_value_cannot_be_set_is_never_asked_for_its_role(self):
        self.check('focus-order-not-settable')

    def test_a_password_field_is_ruled_out_by_its_subrole_alone(self):
        self.check('focus-order-password')

    def test_the_application_element_is_asked_only_for_its_focused_element(self):
        self.check('focus-app-element')

    def test_another_app_quitting_keeps_the_focus_followed(self):
        self.check('focus-other-app-quits')

    def test_no_focus_is_followed_while_the_hotkey_cannot_be_used(self):
        self.check('focus-not-usable')

    def test_an_app_coming_forward_starts_without_text_in_focus(self):
        self.check('focus-switch-starts-without-text')

    def test_each_focus_read_releases_the_application_element(self):
        self.check('focus-read-releases-app-element')

    def test_a_failed_focus_read_gives_the_keys_back_to_the_app(self):
        self.check('focus-read-fails')

    def test_the_focus_code_reads_only_the_kind_of_element_and_polls_nothing(self):
        source = (ROOT / 'AppController.m').read_text()
        self.assertIn(FOCUS_MARK, source)
        self.assertTrue((ROOT / 'FlycutFocusedText.h').exists(), 'FlycutFocusedText.h')
        header = (ROOT / 'FlycutFocusedText.h').read_text()
        section = focus_section(source)
        for name, text in (('FlycutFocusedText.h', header), ('AppController.m focus section', section)):
            self.assertLessEqual(set(re.findall(r'\bkAX\w*Attribute\b', text)), FOCUS_ATTRIBUTES, name)
            # The one role without a constant in the SDK.
            self.assertLessEqual(set(re.findall(r'["\']AX[A-Z]\w*["\']', text)), {'"AXWebArea"'}, name)
            for call in ('AXUIElementCopyAttributeNames', 'AXUIElementCopyAttributeValue(', 'AXUIElementCopyParameterizedAttributeValue',
                         'kAXTitleAttribute', 'kAXDescriptionAttribute', 'kAXSelectedText', 'localizedName',
                         'NSTimer', 'afterDelay', 'dispatch_after', 'sleep(', 'NSRunLoop'):
                self.assertNotIn(call, text, name)
            # The value is never read: it is only asked whether it can be set.
            for line in text.splitlines():
                if 'kAXValueAttribute' in line:
                    self.assertIn('AXUIElementIsAttributeSettable(', line, name)
        self.assertIn('AXUIElementIsAttributeSettable(', header)
        self.assertIn('kAXFocusedUIElementChangedNotification', section)
        self.assertIn('AXObserverRemoveNotification(', section)
        self.assertIn('CFRunLoopRemoveSource(', section)
        update = method_body(source, '- (void)updatePlainPasteHotKeyRegistration')
        self.assertEqual(source.count('[self followFrontmostFocus:'), 1)
        self.assertIn('[self followFrontmostFocus:', update)
        quit = method_body(source, '- (void)applicationWillTerminate:(NSNotification *)notification')
        self.assertIn('[self stopFollowingFocus];', quit)


if __name__ == '__main__':
    unittest.main()
