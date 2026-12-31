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
# Phone app icons. A right-pointing triangle looks left of centre when its outline is centred, so it is nudged right.
# The nudge is halfway between centring the outline and centring the weight; the foreground stays inside the 66 dp safe circle.
T=$(mktemp -d)
convert $S/mark.png -trim +repage $T/mark.png
convert -size 1024x1024 xc:none -fill '#0b0e14' -draw "roundrectangle 0,0 1023,1023 230,230" \( $T/mark.png -resize x720 \) -gravity center -geometry +50+0 -composite $T/legacy.png
convert $T/mark.png -resize 170x $T/small.png
convert -size 432x432 xc:none $T/small.png -gravity northwest -geometry +145+$(( (432 - $(identify -format %h $T/small.png)) / 2 )) -composite $T/front.png
for d in mdpi:48:108 hdpi:72:162 xhdpi:96:216 xxhdpi:144:324 xxxhdpi:192:432; do
  IFS=: read -r name legacy front <<END
$d
END
  convert $T/legacy.png -resize ${legacy}x${legacy} remote/icons/mipmap-$name/ic_launcher.png
  convert $T/front.png -resize ${front}x${front} remote/icons/mipmap-$name/ic_launcher_foreground.png
done
rm -r "$T"
echo "logo assets rebuilt"
