package io.nimwing.controls;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.res.Configuration;
import android.net.LocalServerSocket;
import android.net.LocalSocket;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Process;
import android.provider.Settings;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.widget.Toast;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.security.NoSuchAlgorithmException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Launched by the authorized shell. There is no boot receiver or reconnect loop. */
public final class ControlsService extends Service {
    private static final String CHANNEL = "session";
    private static final int NOTICE = 1;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService writes = Executors.newSingleThreadExecutor();
    private final Runnable expired = this::stopSelf;
    private LocalServerSocket server;
    private volatile LocalSocket peer;
    private OutputStream output;
    private FloatingBar bar;
    private boolean closed;
    private boolean stopping;

    @Override public IBinder onBind(Intent intent) { return null; }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (bar != null) {
            if (intent != null && "pause".equals(intent.getAction())) request('P');
            if (intent != null && "stop".equals(intent.getAction())) request('X');
            return START_NOT_STICKY;
        }
        String name = intent == null ? null : intent.getStringExtra("socket");
        String token = intent == null ? null : intent.getStringExtra("token");
        if (name == null || !name.matches("nimwing_[0-9a-f]{32}")
                || token == null || !token.matches("[0-9a-f]{64}")) {
            stopSelf();
            return START_NOT_STICKY;
        }
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel(CHANNEL, "Phone controls", NotificationManager.IMPORTANCE_LOW));
        try {
            startForeground(NOTICE, notice("Connecting"));
            if (!Settings.canDrawOverlays(this)) {
                Toast.makeText(this, "Allow Nimwing Controls to display over other apps.",
                        Toast.LENGTH_LONG).show();
                stopSelf();
                return START_NOT_STICKY;
            }
            bar = new FloatingBar(this, () -> request('P'), () -> request('X'));
            server = new LocalServerSocket(name);
            main.postDelayed(expired, 10000);
            new Thread(() -> listen(token), "Nimwing ADB controls").start();
        } catch (IOException | RuntimeException failure) {
            stopSelf();
        }
        return START_NOT_STICKY;
    }

    private Notification.Action action(String label, String command) {
        PendingIntent pending = PendingIntent.getService(this, 0,
                new Intent(this, ControlsService.class).setAction(command), PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Action.Builder(null, label, pending).build();
    }

    private Notification notice(String state) {
        return new Notification.Builder(this, CHANNEL)
                .setSmallIcon(android.R.drawable.ic_media_pause)
                .setContentTitle("Nimwing · " + state)
                .setContentText("Phone session with your computer")
                .setOngoing(true).setOnlyAlertOnce(true)
                .addAction(action("Pause", "pause")).addAction(action("Stop", "stop")).build();
    }

    private void listen(String token) {
        try (LocalSocket link = server.accept()) {
            peer = link;
            if (link.getPeerCredentials().getUid() != Process.SHELL_UID) return;
            link.setSoTimeout(6000);
            InputStream input = link.getInputStream();
            OutputStream sink = link.getOutputStream();
            ControlLink.authenticate(input, sink, token);
            main.post(() -> {
                main.removeCallbacks(expired);
                output = sink;
            });
            while (true) {
                int code = input.read();
                if (code == 'X' || code == -1) return;
                if (code == '.') {
                    // A stuck UI or revoked overlay permission must also stop the host.
                    main.post(() -> {
                        if (Settings.canDrawOverlays(this)) send('.');
                        else stopSelf();
                    });
                } else {
                    String label = ControlLink.label(code);
                    main.post(() -> {
                        if (closed || stopping) return;
                        bar.update(label);
                        getSystemService(NotificationManager.class).notify(NOTICE, notice(label));
                    });
                }
            }
        } catch (IOException | NoSuchAlgorithmException disconnected) {
            // No reconnect: the host treats any connection loss as Stop.
        } finally {
            main.post(this::stopSelf);
        }
    }

    private void request(char command) {
        if (closed || stopping) return;
        if (command == 'P' && !bar.canPause()) return;
        if (output == null) {
            stopSelf();  // Abort setup if the user intervenes before authentication.
            return;
        }
        stopping = command == 'X';
        bar.update(stopping ? "Stopping" : "Pausing");
        send(command);
        if (stopping) main.postDelayed(expired, 1500);
    }

    private void send(char code) {
        if (closed || output == null) return;
        writes.execute(() -> {
            try {
                output.write(code);
            } catch (IOException disconnected) {
                main.post(this::stopSelf);
            }
        });
    }

    @Override public void onConfigurationChanged(Configuration configuration) {
        super.onConfigurationChanged(configuration);
        if (bar != null) bar.resetPosition();
    }

    @Override public void onDestroy() {
        closed = true;
        main.removeCallbacksAndMessages(null);
        writes.shutdownNow();
        if (server != null) {
            // Wake accept() even if the host disappeared before connecting.
            try { Os.shutdown(server.getFileDescriptor(), OsConstants.SHUT_RDWR); }
            catch (ErrnoException ignored) { }
            try { server.close(); } catch (IOException ignored) { }
        }
        if (peer != null) {
            try { peer.shutdownInput(); } catch (IOException ignored) { }
            try { peer.close(); } catch (IOException ignored) { }
        }
        if (bar != null) bar.remove();
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }
}
