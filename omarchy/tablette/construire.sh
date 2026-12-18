#!/usr/bin/env bash
# Construit l'application « Jarvis Mur » (APK) de la tablette murale, sans Gradle : aapt2, javac, d8, zipalign,
# apksigner du SDK Android (~/Android/Sdk : cmdline-tools, platforms;android-36, build-tools;37.0.0).
#
#   omarchy/tablette/construire.sh [--adresse https://<ProDesk>:8774/] [--murale] [--installer] [--appareil SERIE]
#
# Par défaut, une version de TEST : une application ordinaire, qui ne change rien à la tablette (ni écran d'accueil,
# ni démarrage automatique, ni passage au-dessus du verrouillage). --murale : la vraie tablette du mur.
#
# Pris sur la machine au moment de construire, jamais dans le dépôt :
#   - l'autorité de Jarvis (~/.config/jarvis/tablette/ca.pem, créée par le Core au premier démarrage de la tablette) :
#     l'application n'accepte que les certificats qu'elle a signés ;
#   - l'adresse du Core (par défaut l'adresse locale de cette machine, port 8774) ;
#   - la clé de signature (~/.config/jarvis/tablette/signature.jks, créée la première fois ; garde-la : une autre clé
#     oblige à désinstaller l'application avant de la réinstaller).
# --installer : adb install -r sur la tablette branchée, puis lance l'application.
set -euo pipefail
ICI=$(cd "$(dirname "$0")" && pwd)
SDK=${ANDROID_HOME:-$HOME/Android/Sdk}
BT=$SDK/build-tools/37.0.0
JAR=$SDK/platforms/android-36/android.jar
CFG=${JARVIS_TABLETTE_DIR:-$HOME/.config/jarvis/tablette}
B=$ICI/build
ADRESSE=""; INSTALLER=0; MURALE=0; APPAREIL=""
while (($#)); do case $1 in
  --adresse) ADRESSE=${2:-}; shift ;; --installer) INSTALLER=1 ;; --murale) MURALE=1 ;;
  --appareil) APPAREIL=${2:-}; shift ;;
  -h|--help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  *) echo "option inconnue : $1" >&2; exit 2 ;; esac; shift; done

for f in "$BT/aapt2" "$BT/d8" "$BT/zipalign" "$BT/apksigner" "$JAR"; do
  [[ -e $f ]] || { echo "SDK Android incomplet : $f manque (sdkmanager \"platforms;android-36\" \"build-tools;37.0.0\")" >&2; exit 1; }
done
[[ -f $CFG/ca.pem ]] || { echo "pas d'autorité de Jarvis ($CFG/ca.pem) : démarre le Core une fois avec la tablette activée" >&2; exit 1; }
if [[ -z $ADRESSE ]]; then
  ip=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src"){print $(i+1); exit}}')
  [[ -n $ip ]] || { echo "adresse locale introuvable : donne --adresse https://…:8774/" >&2; exit 1; }
  ADRESSE="https://$ip:8774/"
fi
[[ $ADRESSE =~ ^https://[A-Za-z0-9.:-]+(:[0-9]+)?/$ ]] || { echo "adresse attendue : https://hôte:port/" >&2; exit 2; }

rm -rf "$B"; mkdir -p "$B/res/values" "$B/res/raw" "$B/gen" "$B/classes" "$B/dex"
cp -r "$ICI/res/." "$B/res/"
cp "$CFG/ca.pem" "$B/res/raw/ca.pem"
cat > "$B/res/values/config.xml" <<EOF
<?xml version="1.0" encoding="utf-8"?>
<resources><string name="adresse" translatable="false">$ADRESSE</string>
<bool name="murale">$([[ $MURALE == 1 ]] && echo true || echo false)</bool></resources>
EOF
if ((MURALE)); then
  sed 's#<!-- /\{0,1\}MURALE[^>]*-->##g' "$ICI/AndroidManifest.xml" > "$B/AndroidManifest.xml"
else                                     # version de test : les blocs MURALE sont retirés
  perl -0pe 's/<!-- MURALE.*?<!-- \/MURALE -->//gs' "$ICI/AndroidManifest.xml" > "$B/AndroidManifest.xml"
fi

"$BT/aapt2" compile --dir "$B/res" -o "$B/res.zip"
"$BT/aapt2" link -I "$JAR" --manifest "$B/AndroidManifest.xml" --java "$B/gen" -o "$B/base.apk" "$B/res.zip" \
  --min-sdk-version 24 --target-sdk-version 35 --auto-add-overlay
javac -nowarn --release 17 -encoding UTF-8 -classpath "$JAR" -d "$B/classes" \
  $(find "$ICI/src" "$B/gen" -name '*.java')
"$BT/d8" --min-api 24 --lib "$JAR" --output "$B/dex" $(find "$B/classes" -name '*.class')
cp "$B/base.apk" "$B/non-signee.apk"
(cd "$B/dex" && zip -q -j "$B/non-signee.apk" classes.dex)
"$BT/zipalign" -f -p 4 "$B/non-signee.apk" "$B/alignee.apk"

if [[ ! -f $CFG/signature.jks ]]; then
  umask 077
  { head -c 24 /dev/urandom | base64 | tr -d '/+=\n'; echo; } > "$CFG/signature.mdp"
  keytool -genkeypair -keystore "$CFG/signature.jks" -alias jarvis -keyalg EC -groupname secp256r1 -validity 10000 \
    -dname "CN=Jarvis Mur" -storepass:file "$CFG/signature.mdp" -keypass:file "$CFG/signature.mdp" >/dev/null 2>&1
fi
"$BT/apksigner" sign --ks "$CFG/signature.jks" --ks-pass "file:$CFG/signature.mdp" \
  --out "$B/jarvis-mur.apk" "$B/alignee.apk"
"$BT/apksigner" verify "$B/jarvis-mur.apk"
echo "construite : $B/jarvis-mur.apk ($(du -h "$B/jarvis-mur.apk" | cut -f1))"

if ((INSTALLER)); then
  A=(adb); [[ -n $APPAREIL ]] && A=(adb -s "$APPAREIL")
  "${A[@]}" install -r "$B/jarvis-mur.apk"
  "${A[@]}" shell pm grant fr.jarvis.mur android.permission.RECORD_AUDIO
  "${A[@]}" shell pm grant fr.jarvis.mur android.permission.CAMERA
  "${A[@]}" shell am start -n fr.jarvis.mur/.Principale
fi
