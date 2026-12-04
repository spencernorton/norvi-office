/* Eased replay of discrete wheel notches. Pure arithmetic, no GTK: header.c
 * feeds it notch times and turns the units it returns into smooth-scroll
 * events, and test_scroll.c checks it on its own.
 *
 * One notch is SCROLL_UNITS_PER_NOTCH units (LibreOffice scales a smooth delta of
 * 1.0 by 120, the value of one wheel click, and scrolls three lines for it).
 * Each notch is spent along an ease-out curve over the given duration. Notches
 * that arrive while earlier ones are still moving add to them, so a spinning
 * wheel accelerates instead of queueing. A notch in the opposite direction
 * cancels the movement still owed in the old direction. The units handed out
 * always add up to whole notches, so the document ends exactly where one
 * unsmoothed notch per click would have left it. */
#ifndef NORVI_SMOOTH_SCROLL_H
#define NORVI_SMOOTH_SCROLL_H

#include <glib.h>

#define SCROLL_UNITS_PER_NOTCH 120
#define SCROLL_MAX_NOTCHES 32

typedef struct {
    gint64 start;
    gint units, emitted;
} ScrollNotch;

typedef struct {
    ScrollNotch notch[SCROLL_MAX_NOTCHES];
    guint count;
    gint carry; /* units of a notch dropped for lack of room, paid at the next step */
} ScrollAxis;

/* Cumulative share of a notch spent after a fraction u of its duration. */
static inline gdouble scroll_ease(gdouble u) {
    if (u <= 0)
        return 0;
    if (u >= 1)
        return 1;
    gdouble v = 1 - u;
    return 1 - v * v * v;
}

static inline void scroll_axis_clear(ScrollAxis *axis) {
    axis->count = 0;
    axis->carry = 0;
}

static inline gboolean scroll_axis_busy(const ScrollAxis *axis) {
    return axis->count > 0 || axis->carry != 0;
}

static inline void scroll_axis_add(ScrollAxis *axis, gint64 now, gint units) {
    guint kept = 0;
    for (guint i = 0; i < axis->count; i++) {
        ScrollNotch *old = &axis->notch[i];
        gboolean opposite = (old->units > 0) != (units > 0);
        if (opposite)
            continue; /* the rest of an old-direction notch is dropped */
        axis->notch[kept++] = *old;
    }
    axis->count = kept;
    if (axis->count == SCROLL_MAX_NOTCHES) {
        axis->carry += axis->notch[0].units - axis->notch[0].emitted;
        for (guint i = 1; i < axis->count; i++)
            axis->notch[i - 1] = axis->notch[i];
        axis->count--;
    }
    axis->notch[axis->count++] = (ScrollNotch){.start = now, .units = units, .emitted = 0};
}

/* Units to deliver at time now; finished notches leave the queue. */
static inline gint scroll_axis_step(ScrollAxis *axis, gint64 now, gint64 duration) {
    gint total = axis->carry;
    axis->carry = 0;
    guint kept = 0;
    for (guint i = 0; i < axis->count; i++) {
        ScrollNotch *notch = &axis->notch[i];
        gdouble u = duration > 0 ? (gdouble)(now - notch->start) / duration : 1;
        gint target = u >= 1 ? notch->units : (gint)(notch->units * scroll_ease(u) + (notch->units < 0 ? -0.5 : 0.5));
        total += target - notch->emitted;
        notch->emitted = target;
        if (u < 1)
            axis->notch[kept++] = *notch;
    }
    axis->count = kept;
    return total;
}

#endif
