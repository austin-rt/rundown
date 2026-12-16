package app.rundown.tv;

import android.accessibilityservice.AccessibilityService;
import android.content.Intent;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import java.util.List;

/**
 * Google TV resets "display over other apps" for sideloaded apps at every boot; an enabled accessibility service is the
 * exemption that survives, so it is what lets the calendar come to the front. It also accepts the "allow wireless
 * debugging on this network" prompt, which the mesh's several access points raise again after a reboot.
 */
public class StartupAccessibility extends AccessibilityService {
    @Override
    protected void onServiceConnected() {
        startForegroundService(new Intent(this, BoardService.class));
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
        AccessibilityNodeInfo root = getRootInActiveWindow();
        if (root == null || root.findAccessibilityNodeInfosByText("wireless debugging").isEmpty()) return;
        click(root, "Always allow");
        click(root, "Allow");
    }

    private static void click(AccessibilityNodeInfo root, String label) {
        List<AccessibilityNodeInfo> nodes = root.findAccessibilityNodeInfosByText(label);
        for (AccessibilityNodeInfo n : nodes) {
            AccessibilityNodeInfo target = n;
            while (target != null && !target.isClickable()) target = target.getParent();
            if (target != null) {
                if (target.isCheckable() && target.isChecked()) return;
                target.performAction(AccessibilityNodeInfo.ACTION_CLICK);
                return;
            }
        }
    }

    @Override
    public void onInterrupt() {
    }
}
