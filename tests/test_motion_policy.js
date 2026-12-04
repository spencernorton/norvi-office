import {CLOSE_DURATION, TYPE, isOfficePopup, openMotion, opensBelow} from '../norvi-office/experiments/motion/motionPolicy.js';

const check = (condition, message) => {
    if (!condition)
        throw new Error(message);
};

// Mutter maps xdg_popup as DROPDOWN_MENU with the parent's class.
check(isOfficePopup(TYPE.DROPDOWN_MENU, null, 'libreoffice-calc'), 'a Calc dropdown animates');
check(isOfficePopup(TYPE.POPUP_MENU, 'libreoffice-writer', null), 'an X11 context menu animates');
check(isOfficePopup(TYPE.COMBO, '', 'libreoffice-impress'), 'a combo list animates');
check(isOfficePopup(TYPE.TOOLTIP, null, 'org.libreoffice.LibreOffice.draw'), 'a tooltip animates');
check(isOfficePopup(TYPE.DROPDOWN_MENU, null, 'libreoffice-startcenter'), 'Start Center popups animate');

check(!isOfficePopup(0, 'libreoffice-calc', null), 'the document window is never animated here');
check(!isOfficePopup(3, null, 'libreoffice-calc'), 'dialogs keep the shell animation');
check(!isOfficePopup(TYPE.DROPDOWN_MENU, null, 'org.gnome.Nautilus'), 'other applications are untouched');
check(!isOfficePopup(TYPE.DROPDOWN_MENU, null, null), 'a popup of unknown origin is untouched');
check(!isOfficePopup(TYPE.DROPDOWN_MENU, 'libreoffice-calc-evil', null), 'the class match is exact');
check(!isOfficePopup(12, null, 'libreoffice-calc'), 'notifications are not popups');

const menu = openMotion(TYPE.DROPDOWN_MENU, true);
check(menu.duration === 120 && menu.offset === -5, 'a menu opening downward settles from 5 px above');
check(openMotion(TYPE.DROPDOWN_MENU, false).offset === 5, 'a flipped menu settles from below');
check(openMotion(TYPE.TOOLTIP, true).duration === 100 && Math.abs(openMotion(TYPE.TOOLTIP, true).offset) === 3,
    'a tooltip is shorter and shifts less');
check(CLOSE_DURATION === 80, 'close is a quick fade');
check(opensBelow(100, 300, 90) && opensBelow(100, 300, 240), 'pointer above the middle: opens downward');
check(!opensBelow(100, 300, 400), 'pointer below the middle: flipped above');
print('9 motion policy checks passed');
