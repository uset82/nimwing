package io.nimwing.controls;

import android.Manifest;
import android.app.Activity;
import android.app.NotificationManager;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.content.pm.PackageManager;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

/** Permission setup only. Opening this screen cannot start a session. */
public final class SetupActivity extends Activity {
    private LinearLayout column;
    private TextView status;
    private Button overlay;
    private Button notifications;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        ScrollView page = new ScrollView(this);
        page.setBackgroundColor(0xff090c14);
        page.setFitsSystemWindows(true);
        column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setPadding(dp(24), dp(36), dp(24), dp(36));
        page.addView(column);
        ImageView mark = new ImageView(this);
        mark.setImageResource(getApplicationInfo().icon);
        column.addView(mark, dp(60), dp(60));
        text("Nimwing Controls", 27).setTypeface(Typeface.DEFAULT_BOLD);
        status = text("", 18);
        status.setAccessibilityLiveRegion(TextView.ACCESSIBILITY_LIVE_REGION_POLITE);
        text("Keep Pause and Stop within reach while your authorized computer controls this phone. "
                + "In Android settings, select Nimwing Controls and allow display over other apps.", 16);
        overlay = button();
        overlay.setOnClickListener(v -> openSettings(new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                Uri.parse("package:" + getPackageName()))));
        text("Notifications add a second set of controls when an app hides the floating bar.", 16);
        notifications = button();
        notifications.setOnClickListener(v -> {
            if (Build.VERSION.SDK_INT >= 33
                    && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                    && !getPreferences(MODE_PRIVATE).getBoolean("requested", false)) {
                getPreferences(MODE_PRIVATE).edit().putBoolean("requested", true).apply();
                requestPermissions(new String[] { Manifest.permission.POST_NOTIFICATIONS }, 1);
            } else {
                openSettings(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                        .putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()));
            }
        });
        text("Start a session from Nimwing on your computer. Drag the status to move the bar, "
                + "or tap it to switch edges. Resume on the computer. "
                + "The bar closes when the session ends.", 16);
        Button done = button();
        done.setText("Done");
        done.setOnClickListener(v -> finish());
        setContentView(page);
    }

    private void openSettings(Intent intent) {
        try {
            startActivity(intent);
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, "Open Android settings and find Nimwing Controls under Apps.",
                    Toast.LENGTH_LONG).show();
        }
    }

    @Override public void onResume() {
        super.onResume();
        boolean allowed = Settings.canDrawOverlays(this);
        status.setText(allowed ? "Ready for a computer session" : "Allow floating controls");
        status.setTextColor(allowed ? 0xff55debd : 0xfff5b84b);
        overlay.setText(allowed ? "Manage floating controls" : "Open overlay settings");
        notifications.setText(getSystemService(NotificationManager.class).areNotificationsEnabled()
                ? "Manage notifications" : "Allow notifications");
    }

    private int dp(int n) {
        return Math.round(n * getResources().getDisplayMetrics().density);
    }

    private TextView text(String label, int size) {
        TextView view = new TextView(this);
        view.setText(label);
        view.setTextSize(size);
        view.setTextColor(size > 16 ? 0xffffffff : 0xffc7d1e6);
        view.setPadding(0, dp(18), 0, dp(8));
        column.addView(view);
        return view;
    }

    private Button button() {
        Button view = new Button(this);
        view.setAllCaps(false);
        view.setMinHeight(dp(56));
        view.setTextColor(0xffffffff);
        view.setBackgroundTintList(ColorStateList.valueOf(0xff2654d6));
        column.addView(view);
        return view;
    }
}
