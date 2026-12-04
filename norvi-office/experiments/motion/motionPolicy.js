// Pure decisions for the Office motion extension, kept free of Shell imports so
// gjs can test them. Meta.WindowType numbers are the stable mutter enum values.
export const TYPE = {DROPDOWN_MENU: 9, POPUP_MENU: 10, TOOLTIP: 11, COMBO: 13};

const OFFICE_CLASS = /^(?:org\.libreoffice\.LibreOffice\.|libreoffice-)(writer|calc|impress|draw|base|math|startcenter)$/i;

// Mutter maps every xdg_popup as DROPDOWN_MENU; the other three cover X11 and
// legacy clients. A popup carries no class of its own on some stacks, so the
// class of the window it is transient for decides.
export function isOfficePopup(type, ownClass, parentClass) {
    if (!Object.values(TYPE).includes(type))
        return false;
    return OFFICE_CLASS.test(ownClass ?? '') || OFFICE_CLASS.test(parentClass ?? '');
}

// Open: fade plus a short settle from the anchor side. Close: fade only.
// Tooltips settle by less, so a hover never feels like a menu.
export function openMotion(type, opensBelow) {
    const distance = type === TYPE.TOOLTIP ? 3 : 5;
    return {
        duration: type === TYPE.TOOLTIP ? 100 : 120,
        offset: opensBelow ? -distance : distance,
    };
}

export const CLOSE_DURATION = 80;

// Opens downward when the pointer (the anchor of a click or context menu) is in
// the upper half of the popup; flipped menus sit above the pointer.
export function opensBelow(popupY, popupHeight, pointerY) {
    return pointerY <= popupY + popupHeight / 2;
}
