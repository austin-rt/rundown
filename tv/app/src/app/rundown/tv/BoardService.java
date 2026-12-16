package app.rundown.tv;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ServiceInfo;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.net.wifi.WifiManager;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;

/** Holds Wi-Fi out of power save, keeps wireless debugging on, sets the weekday on and off alarms, and brings the calendar to the front at start and whenever the screen comes on. */
public class BoardService extends Service {
    // Google TV's home screen finishes loading after boot and covers anything started earlier, so the board is raised again.
    private static final long[] RAISE_AFTER_MS = {15000, 45000, 90000};
    private final Handler handler = new Handler(Looper.getMainLooper());
    // Wi-Fi coming up this soon after boot means the system's own start of wireless debugging just failed for lack of a network.
    private static final long BOOT_WINDOW_MS = 10 * 60 * 1000;
    private WifiManager.WifiLock lock;
    private boolean watchingWifi;
    // The first callback only reports the current network, so outside the boot window it is skipped and live sessions are not dropped.
    private volatile boolean restartOnWifiUp;
    // Android starts wireless debugging at boot before Wi-Fi is up, logs "Not connected to any wireless network" and never retries,
    // so it is restarted each time Wi-Fi connects.
    private final ConnectivityManager.NetworkCallback wifiUp = new ConnectivityManager.NetworkCallback() {
        @Override
        public void onAvailable(Network network) {
            if (restartOnWifiUp || SystemClock.elapsedRealtime() < BOOT_WINDOW_MS) restartWirelessDebugging();
            restartOnWifiUp = true;
        }
    };
    private final BroadcastReceiver screenOn = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            showBoard();
        }
    };

    @Override
    public void onCreate() {
        super.onCreate();
        NotificationManager nm = getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel("board", "Rundown", NotificationManager.IMPORTANCE_MIN));
        Notification n = new Notification.Builder(this, "board")
                .setContentTitle("Rundown is running")
                .setSmallIcon(android.R.drawable.ic_menu_my_calendar)
                .build();
        startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        // Some mesh routers drop a device whose Wi-Fi chip naps; a high-perf lock keeps power save off.
        lock = getSystemService(WifiManager.class).createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "rundown");
        lock.setReferenceCounted(false);
        lock.acquire();
        registerReceiver(screenOn, new IntentFilter(Intent.ACTION_SCREEN_ON));
        keepAccessibilityServiceOn();
        Schedule.arm(this);
        showBoard();
        for (long delay : RAISE_AFTER_MS) {
            handler.postDelayed(new Runnable() {
                @Override
                public void run() {
                    showBoard();
                }
            }, delay);
        }
    }

    /** The accessibility service is what lets the calendar open from the background; this re-enables it if a setting reset cleared it. */
    private void keepAccessibilityServiceOn() {
        String me = getPackageName() + "/" + StartupAccessibility.class.getName();
        try {
            String on = Settings.Secure.getString(getContentResolver(), Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES);
            if (on == null || !on.contains(me)) {
                Settings.Secure.putString(getContentResolver(), Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES,
                        on == null || on.isEmpty() ? me : on + ":" + me);
            }
            Settings.Secure.putInt(getContentResolver(), Settings.Secure.ACCESSIBILITY_ENABLED, 1);
        } catch (SecurityException e) {
            // WRITE_SECURE_SETTINGS is granted over ADB after install.
        }
    }

    /** Flips the wireless debugging switch off and on, which makes Android start it on the network that is now up. */
    private void restartWirelessDebugging() {
        try {
            Settings.Global.putInt(getContentResolver(), "adb_wifi_enabled", 0);
            Thread.sleep(1500);
            Settings.Global.putInt(getContentResolver(), "adb_wifi_enabled", 1);
        } catch (SecurityException | InterruptedException e) {
            // WRITE_SECURE_SETTINGS is granted over ADB after install; without it the switch is left as it is.
        }
    }

    private void showBoard() {
        startActivity(new Intent(this, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_REORDER_TO_FRONT));
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (!watchingWifi) {
            getSystemService(ConnectivityManager.class).registerNetworkCallback(
                    new NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build(), wifiUp);
            watchingWifi = true;
        }
        return START_STICKY;
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public void onDestroy() {
        handler.removeCallbacksAndMessages(null);
        if (watchingWifi) getSystemService(ConnectivityManager.class).unregisterNetworkCallback(wifiUp);
        unregisterReceiver(screenOn);
        if (lock != null) lock.release();
        super.onDestroy();
    }
}
