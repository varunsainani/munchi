#!/usr/bin/env bash
# Sets Munchi up on Ubuntu 24.04 with an X11 session. Safe to run again.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)/laptop"
venv="${MUNCHI_VENV:-$here/.venv}"
models="${MUNCHI_MODELS:-$HOME/.local/share/munchi/models}"
releases="https://github.com/k2-fsa/sherpa-onnx/releases/download"
export PYTHONNOUSERSITE=1

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

[ "${XDG_SESSION_TYPE:-x11}" = x11 ] || echo "Note: choose “Ubuntu on Xorg” on the login screen. Munchi can't move windows on Wayland."
missing=()
for tool in python3 xdotool ffmpeg google-chrome wpctl gio; do command -v "$tool" >/dev/null || missing+=("$tool"); done
python3 -c 'import gi; gi.require_version("Gtk", "4.0")' 2>/dev/null || missing+=("python3-gi with gir1.2-gtk-4.0")
if [ ${#missing[@]} -gt 0 ]; then echo "Please install these first: ${missing[*]}"; exit 1; fi

say "Python packages"
[ -x "$venv/bin/python" ] || python3 -m venv --system-site-packages "$venv"
# Conflicts it mentions are about system tools outside this folder, which are not touched.
"$venv/bin/pip" install -q --disable-pip-version-check -e "$here[dev]" 2> >(grep -v incompatible >&2)

if ! python3 -c 'import gi._gi_cairo' 2>/dev/null; then
  say "Drawing bridge"
  target="$("$venv/bin/python" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')/gi_cairo_bridge"
  if ! ls "$target"/_gi_cairo*.so >/dev/null 2>&1; then
    # Same package as "sudo apt install python3-gi-cairo", unpacked for Munchi only.
    work="$(mktemp -d)"
    (cd "$work" && apt-get download python3-gi-cairo >/dev/null && dpkg-deb -x python3-gi-cairo_*.deb out)
    mkdir -p "$target"
    find "$work/out" -name '_gi_cairo*.so' -exec cp {} "$target/" \;
    rm -rf "$work"
  fi
fi

say "Speech models (about 560 MB the first time)"
mkdir -p "$models"
fetch() { # release, file, what it becomes
  [ -e "$models/$3" ] && { echo "  have $3"; return; }
  echo "  getting $3"
  curl -fL --retry 5 --retry-all-errors -# "$releases/$1/$2" -o "$models/$2.part"
  case "$2" in
    *.tar.bz2) tar xjf "$models/$2.part" -C "$models" && rm "$models/$2.part" ;;
    *) mv "$models/$2.part" "$models/$2" ;;
  esac
}
fetch asr-models sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8.tar.bz2 sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8
fetch speech-enhancement-models sherpa-onnx-voxlock-int8.tar.bz2 sherpa-onnx-voxlock-int8
fetch speaker-recongition-models 3dspeaker_speech_eres2net_sv_en_voxceleb_16k.onnx 3dspeaker_speech_eres2net_sv_en_voxceleb_16k.onnx

say "The munchi command"
mkdir -p "$HOME/.local/bin"
cat > "$HOME/.local/bin/munchi" <<EOF
#!/usr/bin/env bash
export PYTHONNOUSERSITE=1
exec "$venv/bin/python" -m munchi "\$@"
EOF
chmod +x "$HOME/.local/bin/munchi"
"$HOME/.local/bin/munchi" check
