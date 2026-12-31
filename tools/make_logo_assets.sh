#!/bin/sh
# Rebuild every icon from the logo sources:  static/pulse/mark.png (transparent, 1024 px)  and  static/pulse/icon.png (the mark on a dark tile).
# icon.png is made from mark.png when it is missing. Needs ImageMagick.
set -e
cd "$(dirname "$0")/.."
S=static/pulse
[ -f $S/icon.png ] || convert -size 1024x1024 xc:none -fill '#0b0e14' -draw "roundrectangle 0,0 1023,1023 230,230" \( $S/mark.png -resize 720x720 \) -gravity center -composite $S/icon.png
for n in 16 32 96; do convert $S/icon.png -resize ${n}x${n} $S/favicon-${n}x${n}.png; done
convert $S/favicon-16x16.png $S/favicon-32x32.png $S/favicon-96x96.png $S/favicon.ico
convert $S/icon.png -resize 180x180 $S/apple-touch-icon.png
for n in 192 512; do
  convert $S/icon.png -resize ${n}x${n} $S/android-chrome-${n}x${n}.png
  cp $S/android-chrome-${n}x${n}.png $S/web-app-manifest-${n}x${n}.png
done
convert $S/mark.png -resize 512x512 static/server-logo.png
for d in mdpi:48 hdpi:72 xhdpi:96 xxhdpi:144 xxxhdpi:192; do
  convert $S/icon.png -resize ${d#*:}x${d#*:} remote/icons/mipmap-${d%:*}/ic_launcher.png
done
echo "logo assets rebuilt"
