package app.rundown.tv;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.app.admin.DevicePolicyManager;
import android.content.BroadcastReceiver;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.os.PowerManager;
import java.util.Calendar;

/** Wakes the device at the configured on hour and puts it to sleep at the off hour on weekdays; HDMI-CEC turns the TV on and off with it. */
public class Schedule extends BroadcastReceiver {
    static final String ON = "app.rundown.tv.ON";
    static final String OFF = "app.rundown.tv.OFF";

    /** Sets the next weekday on and off alarms, replacing any already set. */
    static void arm(Context c) {
        AlarmManager am = c.getSystemService(AlarmManager.class);
        set(am, c, ON, next(c.getResources().getInteger(R.integer.on_hour)));
        set(am, c, OFF, next(c.getResources().getInteger(R.integer.off_hour)));
    }

    private static long next(int hour) {
        Calendar t = Calendar.getInstance();
        t.set(Calendar.HOUR_OF_DAY, hour);
        t.set(Calendar.MINUTE, 0);
        t.set(Calendar.SECOND, 0);
        t.set(Calendar.MILLISECOND, 0);
        while (t.getTimeInMillis() <= System.currentTimeMillis()
                || t.get(Calendar.DAY_OF_WEEK) == Calendar.SATURDAY || t.get(Calendar.DAY_OF_WEEK) == Calendar.SUNDAY) {
            t.add(Calendar.DAY_OF_MONTH, 1);
        }
        return t.getTimeInMillis();
    }

    private static void set(AlarmManager am, Context c, String action, long at) {
        PendingIntent pi = PendingIntent.getBroadcast(c, action.hashCode(), new Intent(action).setClass(c, Schedule.class),
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        // An alarm clock alarm wakes the device from sleep and is never deferred.
        am.setAlarmClock(new AlarmManager.AlarmClockInfo(at, null), pi);
    }

    @Override
    public void onReceive(Context c, Intent intent) {
        if (ON.equals(intent.getAction())) {
            @SuppressWarnings("deprecation")
            PowerManager.WakeLock wake = c.getSystemService(PowerManager.class).newWakeLock(
                    PowerManager.FULL_WAKE_LOCK | PowerManager.ACQUIRE_CAUSES_WAKEUP | PowerManager.ON_AFTER_RELEASE, "rundown:on");
            wake.acquire(10000);
            c.startActivity(new Intent(c, MainActivity.class)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_REORDER_TO_FRONT));
        } else if (OFF.equals(intent.getAction())) {
            DevicePolicyManager dpm = c.getSystemService(DevicePolicyManager.class);
            if (dpm.isAdminActive(new ComponentName(c, Admin.class))) dpm.lockNow();
        }
        arm(c);
    }
}
