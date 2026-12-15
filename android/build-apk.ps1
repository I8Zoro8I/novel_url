param(
 [Parameter(Mandatory)][string]$Tools,
 [Parameter(Mandatory)][string]$Platform,
 [Parameter(Mandatory)][string]$KeyStore,
 [Parameter(Mandatory)][string]$Output
)
$ErrorActionPreference='Stop'
function Check-Result {
    if ($LASTEXITCODE -ne 0) { throw "Build tool returned $LASTEXITCODE" }
}
$src=Join-Path $PSScriptRoot 'app/src/main'
$out=Join-Path $PSScriptRoot 'build/manual'
$assets=(Resolve-Path "$PSScriptRoot/../pc-web").Path
$jar=Join-Path $Platform 'android.jar'
New-Item -Type Directory -Force "$out/classes","$out/dex" | Out-Null
if (!$env:SHIJUAN_KEY_PASSWORD) { throw 'Please set SHIJUAN_KEY_PASSWORD' }
if (!(Test-Path -LiteralPath $KeyStore)) {
    keytool -genkeypair -keystore $KeyStore -alias shijuan -dname 'CN=Shijuan Local' -keyalg RSA -keysize 3072 -validity 10000 -storepass:env SHIJUAN_KEY_PASSWORD
    Check-Result
}
$manifest=(Get-Content "$src/AndroidManifest.xml" -Raw -Encoding UTF8).Replace('<manifest ', '<manifest package="cn.shijuan.reader" ')
[IO.File]::WriteAllText("$out/AndroidManifest.xml",$manifest,[Text.UTF8Encoding]::new($false))
& "$Tools/aapt2.exe" compile --dir "$src/res" -o "$out/res.zip"
Check-Result
& "$Tools/aapt2.exe" link -o "$out/app.apk" -I $jar --manifest "$out/AndroidManifest.xml" -A $assets --min-sdk-version 29 --target-sdk-version 35 --version-code 2 --version-name 1.1.1 "$out/res.zip"
Check-Result
javac -encoding UTF-8 --release 8 -classpath $jar -d "$out/classes" "$src/java/cn/shijuan/reader/MainActivity.java"
Check-Result
jar cf "$out/code.jar" -C "$out/classes" .
Check-Result
java -classpath "$Tools/lib/d8.jar" com.android.tools.r8.D8 --min-api 29 --lib $jar --output "$out/dex" "$out/code.jar"
Check-Result
jar uf "$out/app.apk" -C "$out/dex" classes.dex
Check-Result
& "$Tools/zipalign.exe" -f 4 "$out/app.apk" "$out/aligned.apk"
Check-Result
java -jar "$Tools/lib/apksigner.jar" sign --v4-signing-enabled false --ks $KeyStore --ks-pass env:SHIJUAN_KEY_PASSWORD --out $Output "$out/aligned.apk"
Check-Result
java -jar "$Tools/lib/apksigner.jar" verify --verbose $Output
Check-Result
& "$Tools/aapt.exe" dump badging $Output | Select-String 'package:|sdkVersion|launchable-activity'
Check-Result
