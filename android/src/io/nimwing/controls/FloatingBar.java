package io.nimwing.controls;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.PixelFormat;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.hardware.display.DisplayManager;
import android.os.Build;
import android.util.DisplayMetrics;
import android.view.Display;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;

import static android.view.ViewGroup.LayoutParams.WRAP_CONTENT;

/** A touchable window exactly the size of the controls, without keyboard focus. */
final class FloatingBar {
    private final WindowManager windows;
    private final WindowManager.LayoutParams position;
    private final LinearLayout panel;
    private final Button handle;
    private final Button pause;
    private float downX, downY;
    private int initialX, initialY;
    private boolean moved;

    FloatingBar(Context context, Runnable onPause, Runnable onStop) {
        if (Build.VERSION.SDK_INT >= 30) {
            Display display = context.getSystemService(DisplayManager.class).getDisplay(Display.DEFAULT_DISPLAY);
            context = context.createDisplayContext(display)
                    .createWindowContext(WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY, null);
        }
        windows = context.getSystemService(WindowManager.class);
        panel = new LinearLayout(context);
        panel.setGravity(Gravity.CENTER_VERTICAL);
        panel.setPadding(dp(4), dp(2), dp(4), dp(2));
        GradientDrawable surface = new GradientDrawable();
        surface.setCornerRadius(dp(20));
        surface.setColor(0xff121829);
        surface.setStroke(dp(1), 0xff687aa2);
        panel.setBackground(surface);
        handle = button("", 0x00121829, this::switchEdge);
        handle.setTextSize(12);
        handle.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        handle.setOnTouchListener(this::drag);
        pause = button("Pause", 0xff2654d6, onPause);
        button("Stop", 0xffb42645, onStop);
        update("Starting");
        position = new WindowManager.LayoutParams(WRAP_CONTENT, WRAP_CONTENT,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE, PixelFormat.TRANSLUCENT);
        position.gravity = Gravity.TOP | Gravity.LEFT;
        position.x = dp(12);
        position.y = dp(12);
        position.setTitle("Nimwing Controls");
        windows.addView(panel, position);
    }

    private int dp(int n) {
        return Math.round(n * panel.getResources().getDisplayMetrics().density);
    }

    private Button button(String label, int tint, Runnable action) {
        Button button = new Button(panel.getContext());
        button.setText(label);
        button.setAllCaps(false);
        button.setTypeface(Typeface.DEFAULT_BOLD);
        button.setTextColor(0xffffffff);
        button.setTextSize(15);
        button.setMinWidth(dp(72));
        button.setMinHeight(dp(52));
        button.setGravity(Gravity.CENTER);
        button.setPadding(dp(10), dp(6), dp(10), dp(6));
        button.setBackgroundTintList(ColorStateList.valueOf(tint));
        button.setOnClickListener(v -> action.run());
        panel.addView(button, new LinearLayout.LayoutParams(0, WRAP_CONTENT, 1));
        return button;
    }

    void update(String state) {
        handle.setText("Nimwing\n" + state);
        handle.setContentDescription("Nimwing " + state + ". Move controls to opposite edge");
        pause.setEnabled(!("Pausing".equals(state) || "Paused".equals(state) || "Stopping".equals(state)));
        pause.setAlpha(pause.isEnabled() ? 1f : .6f);
    }

    private boolean drag(View view, MotionEvent event) {
        switch (event.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                downX = event.getRawX();
                downY = event.getRawY();
                initialX = position.x;
                initialY = position.y;
                moved = false;
                break;
            case MotionEvent.ACTION_MOVE:
                int dx = Math.round(event.getRawX() - downX);
                int dy = Math.round(event.getRawY() - downY);
                int threshold = ViewConfiguration.get(view.getContext()).getScaledTouchSlop();
                if (moved || Math.abs(dx) > threshold || Math.abs(dy) > threshold) {
                    moved = true;
                    move(initialX + dx, initialY + dy);
                }
                break;
            case MotionEvent.ACTION_UP:
                if (!moved) view.performClick();
                break;
        }
        return true;
    }

    private void move(int x, int y) {
        DisplayMetrics screen = panel.getResources().getDisplayMetrics();
        position.x = Math.max(0, Math.min(x, screen.widthPixels - panel.getWidth()));
        position.y = Math.max(0, Math.min(y, screen.heightPixels - panel.getHeight()));
        windows.updateViewLayout(panel, position);
    }

    private void switchEdge() {
        int height = panel.getResources().getDisplayMetrics().heightPixels;
        move(position.x, position.y < height / 2 ? height - panel.getHeight() - dp(12) : dp(12));
    }

    void resetPosition() { move(dp(12), dp(12)); }

    boolean canPause() { return pause.isEnabled(); }

    void remove() { windows.removeView(panel); }
}
