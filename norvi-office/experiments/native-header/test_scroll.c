#include <stdio.h>
#include <stdlib.h>
#include "smooth_scroll.h"

#define CHECK(condition) do { if (!(condition)) { \
    fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #condition); exit(1); } } while (0)

#define MS 1000

static gint run(ScrollAxis *axis, gint64 from, gint64 to, gint64 duration, gint *peak) {
    gint sum = 0;
    for (gint64 t = from; t <= to; t += 16 * MS) {
        gint step = scroll_axis_step(axis, t, duration);
        sum += step;
        if (peak && abs(step) > *peak)
            *peak = abs(step);
    }
    return sum;
}

int main(void) {
    const gint64 duration = 180 * MS;
    /* One notch is spent exactly, in several steps, front-loaded. */
    ScrollAxis axis = {0};
    scroll_axis_add(&axis, 0, 120);
    gint first = scroll_axis_step(&axis, 16 * MS, duration);
    gint peak = first;
    gint rest = run(&axis, 32 * MS, 400 * MS, duration, &peak);
    CHECK(first + rest == 120);
    CHECK(first > 10 && first < 60);
    CHECK(peak < 120);
    CHECK(!scroll_axis_busy(&axis));

    /* Ten quick notches add up to ten notches whatever the frame timing. */
    scroll_axis_clear(&axis);
    gint sum = 0;
    for (gint i = 0; i < 10; i++) {
        scroll_axis_add(&axis, i * 20 * MS, -120);
        sum += scroll_axis_step(&axis, i * 20 * MS + 7 * MS, duration);
    }
    sum += run(&axis, 400 * MS, 900 * MS, duration, NULL);
    CHECK(sum == -1200);

    /* More notches than the queue holds are not lost. */
    scroll_axis_clear(&axis);
    sum = 0;
    for (gint i = 0; i < SCROLL_MAX_NOTCHES + 9; i++)
        scroll_axis_add(&axis, 0, 120);
    sum += run(&axis, 0, 400 * MS, duration, NULL);
    CHECK(sum == 120 * (SCROLL_MAX_NOTCHES + 9));

    /* A reversal cancels what the old direction still owed, keeping what was paid. */
    scroll_axis_clear(&axis);
    scroll_axis_add(&axis, 0, 120);
    gint paid = scroll_axis_step(&axis, 50 * MS, duration);
    CHECK(paid > 0 && paid < 120);
    scroll_axis_add(&axis, 60 * MS, -120);
    gint after = run(&axis, 60 * MS, 400 * MS, duration, NULL);
    CHECK(paid + after == paid - 120);
    CHECK(!scroll_axis_busy(&axis));

    /* A zero duration (animations off) delivers the whole notch at once. */
    scroll_axis_clear(&axis);
    scroll_axis_add(&axis, 0, 120);
    CHECK(scroll_axis_step(&axis, 0, 0) == 120);
    puts("smooth scroll checks passed");
    return 0;
}
