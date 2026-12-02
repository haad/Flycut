#ifndef FlycutFocusedText_h
#define FlycutFocusedText_h

#import <Foundation/Foundation.h>
#import <ApplicationServices/ApplicationServices.h>
#import "FlycutMenuShortcuts.h"

// An app whose own menu command is on the plain-text hotkey's keys keeps them only while no
// editable text has its keyboard focus (FlycutMenuShortcuts.h): the Finder's "Paste Item
// Exactly" puts the clipboard into a folder as a new file, also while a file is being renamed,
// so in its rename field the keys go to Flycut's paste. Flycut asks the focused element for its
// subrole, whether its value can be set and its role; never for the value, a title or any other
// text, of no element. The focus read asks the application element only for its focused
// element; the menu read asks it only for its menu bar (FlycutMenuShortcuts.h).
//
// The role comes last, and only for a value that can be set: a browser may switch on its
// accessibility support (more CPU and memory, for as long as it runs) when asked for the role of
// its page view, while asking for the subrole or whether the value can be set does not. Reading
// the application element's role has the same effect, so it is never read.

// A password field: its subrole alone rules it out, before anything else is asked.
static inline BOOL FlycutFocusSubroleIsSecure(id subrole)
{
	return [subrole isKindOfClass:[NSString class]] && [subrole isEqualToString:(NSString *)kAXSecureTextFieldSubrole];
}

// The roles of text one can type in. AppKit, WebKit and Chromium give text fields, search
// fields and inputs on web pages AXTextField, multi-line text and editable regions of web
// pages AXTextArea, and an editable web document (a mail being written) AXWebArea.
static inline BOOL FlycutFocusRoleMayTakeText(id role)
{
	if ( ![role isKindOfClass:[NSString class]] )
		return NO;
	return [role isEqualToString:(NSString *)kAXTextFieldRole] || [role isEqualToString:(NSString *)kAXTextAreaRole] ||
	       [role isEqualToString:(NSString *)kAXComboBoxRole] || [role isEqualToString:@"AXWebArea"];
}

// Reads the focused element of an application element and decides: it takes Flycut's paste
// if it is no password field, its value can be set and it has a text role. A password field
// keeps the app's own command, as before this rule; read-only text, lists and anything of an
// unknown kind do too. Four requests at most, one after the other, each waiting at most
// FlycutMenuScanMessagingTimeout for the app (FlycutAXReadMenuValues sets it): the focused
// element; its subrole; unless that is a password field's, whether its value can be set; and
// only if it can, its role. Anything that cannot be read counts as no text. Runs off the main
// thread.
static inline BOOL FlycutAXFocusedElementTakesText(AXUIElementRef application)
{
	NSArray *focus = FlycutAXReadMenuValues((id)application, @[(NSString *)kAXFocusedUIElementAttribute], NULL);
	id element = [focus count] == 1 ? focus[0] : nil;
	if ( element == nil || element == [NSNull null] || CFGetTypeID((CFTypeRef)element) != AXUIElementGetTypeID() )
		return NO;
	NSArray *subrole = FlycutAXReadMenuValues(element, @[(NSString *)kAXSubroleAttribute], NULL);
	if ( [subrole count] != 1 || FlycutFocusSubroleIsSecure(subrole[0]) )
		return NO;
	Boolean settable = false;
	if ( AXUIElementIsAttributeSettable((AXUIElementRef)element, kAXValueAttribute, &settable) != kAXErrorSuccess || !settable )
		return NO;
	NSArray *role = FlycutAXReadMenuValues(element, @[(NSString *)kAXRoleAttribute], NULL);
	return [role count] == 1 && FlycutFocusRoleMayTakeText(role[0]);
}

#endif
