package app.rundown.tv;

import android.app.admin.DeviceAdminReceiver;

/** Device admin with only the force-lock policy, which is how the app puts the device to sleep at the off hour. Activated over ADB. */
public class Admin extends DeviceAdminReceiver {
}
