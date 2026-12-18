package fr.jarvis.mur;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.net.http.SslCertificate;
import android.net.http.SslError;
import android.os.Bundle;
import android.util.Base64;
import android.util.Log;
import android.view.View;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.SslErrorHandler;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import java.io.ByteArrayInputStream;
import java.io.InputStream;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;

/**
 * La tablette murale de Jarvis. Tout le traitement est sur le Core du ProDesk (core/jarvis_core/tablette.py) :
 *  - l'écran est la page du Core (orbe, conversation, maison, Home Assistant), dans une WebView plein écran ;
 *  - le micro est capté ici, en natif (16 kHz, mono, 16 bits, morceaux de 80 ms), et remis à la page, qui l'envoie
 *    au Core sur son WebSocket : la WebView d'Android 7 n'a pas d'AudioWorklet ;
 *  - le certificat du Core est accepté seulement s'il est signé par l'autorité de Jarvis embarquée (res/raw/ca.pem) :
 *    rien à installer sur la tablette, et aucun autre certificat invalide n'est accepté.
 * L'adresse du Core : celle de la construction (res/values/config.xml), ou `--es adresse https://…:8774/`.
 * Deux versions (construire.sh) : de TEST par défaut (application ordinaire : ni écran d'accueil, ni démarrage
 * automatique, ni passage au-dessus du verrouillage, Retour la ferme) ; MURALE avec --murale.
 */
public class Principale extends Activity {
    private static final String TAG = "JarvisMur";
    private static final int TAUX = 16000;
    private static final int BLOC = 1280;                 // 80 ms : ce qu'attend openWakeWord sur le Core

    private WebView vue;
    private X509Certificate autorite;
    private volatile boolean ecoute = false;
    private boolean murale = false;              // construite avec --murale : la vraie tablette du mur
    private Thread fil;

    @Override
    protected void onCreate(Bundle etat) {
        super.onCreate(etat);
        murale = getResources().getBoolean(R.bool.murale);
        // L'écran reste allumé tant que l'application est ouverte (comme une vidéo) ; rien n'est changé dans les
        // réglages de la tablette. Seule la version murale passe au-dessus de l'écran de verrouillage.
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        if (murale) {
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED
                    | WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON
                    | WindowManager.LayoutParams.FLAG_DISMISS_KEYGUARD);
        }
        autorite = lireAutorite();
        WebView.setWebContentsDebuggingEnabled(true);    // chrome://inspect par le câble ADB seulement
        vue = new WebView(this);
        setContentView(vue);
        WebSettings r = vue.getSettings();
        r.setJavaScriptEnabled(true);
        r.setDomStorageEnabled(true);
        r.setMediaPlaybackRequiresUserGesture(false);
        r.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        r.setCacheMode(WebSettings.LOAD_NO_CACHE);
        vue.addJavascriptInterface(new Pont(), "JarvisApp");
        vue.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedSslError(WebView v, SslErrorHandler h, SslError e) {
                if (signeParJarvis(e.getCertificate())) {
                    h.proceed();
                } else {
                    Log.w(TAG, "certificat refusé : pas signé par l'autorité de Jarvis");
                    h.cancel();
                }
            }
        });
        vue.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(PermissionRequest p) {
                p.grant(p.getResources());               // seule la page du Core est chargée ici
            }
        });
        demanderPermissions();
        charger(getIntent());
    }

    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        charger(i);
    }

    private void charger(Intent i) {
        SharedPreferences pref = getSharedPreferences("jarvis", MODE_PRIVATE);
        String donnee = i != null ? i.getStringExtra("adresse") : null;
        if (donnee != null && donnee.matches("^https://[A-Za-z0-9.:\\[\\]-]+(:\\d+)?/?$")) {
            pref.edit().putString("adresse", donnee).apply();
        }
        String adresse = pref.getString("adresse", getString(R.string.adresse));
        if (vue.getUrl() == null || donnee != null) {
            vue.loadUrl(adresse);
        }
    }

    private void demanderPermissions() {
        String[] voulues = {Manifest.permission.RECORD_AUDIO, Manifest.permission.CAMERA};
        for (String p : voulues) {
            if (checkSelfPermission(p) != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(voulues, 1);
                return;
            }
        }
    }

    @Override
    public void onWindowFocusChanged(boolean focus) {
        super.onWindowFocusChanged(focus);
        if (focus) {
            getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_LAYOUT_STABLE | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                    | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN);
        }
    }

    @Override
    public void onBackPressed() {
        if (!murale) {
            super.onBackPressed();                // tablette de test : Retour ferme l'application, comme partout
        }                                         // au mur, Retour ne ferme pas Jarvis
    }

    @Override
    protected void onDestroy() {
        ecoute = false;
        super.onDestroy();
    }

    // ── L'autorité de Jarvis ──
    private X509Certificate lireAutorite() {
        try (InputStream in = getResources().openRawResource(R.raw.ca)) {
            return (X509Certificate) CertificateFactory.getInstance("X.509").generateCertificate(in);
        } catch (Exception ex) {
            Log.e(TAG, "autorité de Jarvis illisible", ex);
            return null;
        }
    }

    private boolean signeParJarvis(SslCertificate c) {
        if (autorite == null || c == null) {
            return false;
        }
        try {
            byte[] brut = SslCertificate.saveState(c).getByteArray("x509-certificate");
            if (brut == null) {
                return false;
            }
            X509Certificate x = (X509Certificate) CertificateFactory.getInstance("X.509")
                    .generateCertificate(new ByteArrayInputStream(brut));
            x.checkValidity();
            x.verify(autorite.getPublicKey());           // signé par NOTRE autorité, rien d'autre
            return true;
        } catch (Exception ex) {
            return false;
        }
    }

    // ── Le micro natif ──
    private void demarrerMicro() {
        if (ecoute || checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            return;
        }
        ecoute = true;
        fil = new Thread(new Runnable() {
            @Override
            public void run() {
                int min = AudioRecord.getMinBufferSize(TAUX, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
                AudioRecord rec = new AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, TAUX,
                        AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, Math.max(min, BLOC * 8));
                if (rec.getState() != AudioRecord.STATE_INITIALIZED) {
                    Log.e(TAG, "micro indisponible");
                    ecoute = false;
                    return;
                }
                byte[] tampon = new byte[BLOC * 2];
                rec.startRecording();
                while (ecoute) {
                    int lus = 0;
                    while (lus < tampon.length && ecoute) {
                        int n = rec.read(tampon, lus, tampon.length - lus);
                        if (n <= 0) {
                            break;
                        }
                        lus += n;
                    }
                    if (lus == tampon.length) {
                        final String b64 = Base64.encodeToString(tampon, Base64.NO_WRAP);
                        vue.post(new Runnable() {
                            @Override
                            public void run() {
                                vue.evaluateJavascript("window.__micro&&window.__micro('" + b64 + "')", null);
                            }
                        });
                    }
                }
                rec.stop();
                rec.release();
            }
        }, "micro");
        fil.start();
    }

    /** Ce que la page peut demander à l'application. */
    private class Pont {
        @JavascriptInterface
        public void micro(boolean ouvrir) {
            if (ouvrir) {
                demarrerMicro();
            } else {
                ecoute = false;
            }
        }

        /** Les applications qu'on peut lancer sur la tablette : [{nom, paquet}], pour que Jarvis puisse les ouvrir. */
        @JavascriptInterface
        public String applis() {
            org.json.JSONArray liste = new org.json.JSONArray();
            try {
                Intent i = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
                PackageManager pm = getPackageManager();
                for (android.content.pm.ResolveInfo r : pm.queryIntentActivities(i, 0)) {
                    String paquet = r.activityInfo.packageName;
                    if (paquet.equals(getPackageName())) {
                        continue;
                    }
                    org.json.JSONObject o = new org.json.JSONObject();
                    o.put("nom", String.valueOf(r.loadLabel(pm)));
                    o.put("paquet", paquet);
                    liste.put(o);
                }
            } catch (Exception ex) {
                Log.w(TAG, "liste des applications", ex);
            }
            return liste.toString();
        }

        /** Ouvre une application déjà installée (demandée par Jarvis). Rien n'est installé ni changé. */
        @JavascriptInterface
        public boolean ouvrir(final String paquet) {
            final Intent i = getPackageManager().getLaunchIntentForPackage(paquet);
            if (i == null) {
                return false;
            }
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    startActivity(i);
                }
            });
            return true;
        }

        /** Une adresse https ouverte dans l'appli `paquet` si elle la prend (Plex sur un titre), sinon par Android. */
        @JavascriptInterface
        public void ouvrirUrl(final String url, final String paquet) {
            if (url == null || !url.startsWith("https://")) {
                return;
            }
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    Intent i = new Intent(Intent.ACTION_VIEW, android.net.Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    if (paquet != null && !paquet.isEmpty()) {
                        i.setPackage(paquet);
                    }
                    try {
                        startActivity(i);
                    } catch (android.content.ActivityNotFoundException ex) {
                        i.setPackage(null);              // l'appli ne prend pas ce lien : Android choisit (navigateur)
                        startActivity(i);
                    }
                }
            });
        }

        /** « ✕ TABLETTE » : Jarvis passe en arrière-plan, on revient à l'écran de la tablette. */
        @JavascriptInterface
        public void reduire() {
            runOnUiThread(new Runnable() {
                @Override
                public void run() {
                    moveTaskToBack(true);
                }
            });
        }

        @JavascriptInterface
        public String version() {
            return "1.0";
        }
    }
}
