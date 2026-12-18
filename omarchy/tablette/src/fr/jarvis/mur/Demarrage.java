package fr.jarvis.mur;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** La tablette redémarre : Jarvis revient à l'écran tout seul. */
public class Demarrage extends BroadcastReceiver {
    @Override
    public void onReceive(Context c, Intent i) {
        if (Intent.ACTION_BOOT_COMPLETED.equals(i.getAction())) {
            Intent ouvrir = new Intent(c, Principale.class);
            ouvrir.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            c.startActivity(ouvrir);
        }
    }
}
