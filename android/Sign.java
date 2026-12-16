import com.android.apksig.ApkSigner;
import com.android.apksig.ApkVerifier;
import java.io.File;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.cert.X509Certificate;
import java.util.List;

/** Build helper only. The APK contains neither this class nor the signing library. */
class Sign {
    public static void main(String[] args) throws Exception {
        char[] password = System.getenv("NIMWING_APK_PASSWORD").toCharArray();
        KeyStore keys = KeyStore.getInstance(new File(args[0]), password);
        var signer = new ApkSigner.SignerConfig.Builder("Nimwing",
                (PrivateKey) keys.getKey("nimwing", password),
                List.of((X509Certificate) keys.getCertificate("nimwing"))).build();
        File output = new File(args[2]);
        new ApkSigner.Builder(List.of(signer)).setInputApk(new File(args[1])).setOutputApk(output)
                .setV1SigningEnabled(false).setV2SigningEnabled(true).setV3SigningEnabled(true)
                .setV4SigningEnabled(false).setDebuggableApkPermitted(false).build().sign();
        var result = new ApkVerifier.Builder(output).build().verify();
        if (!result.isVerified() || !result.isVerifiedUsingV2Scheme() || !result.isVerifiedUsingV3Scheme()) {
            throw new IllegalStateException("APK verification failed " + result.getErrors());
        }
        System.out.println("Verified APK v2 and v3 signatures");
    }
}
