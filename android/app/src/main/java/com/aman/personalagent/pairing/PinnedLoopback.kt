package com.aman.personalagent.pairing

import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.net.Proxy
import java.net.URL
import java.security.KeyStore
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManager
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager

/** Exact pin is the local trust anchor, not a permissive or trust-all manager. */
internal class PinnedPhoneTrust(private val pin: String): X509TrustManager {
    init { require(PhoneProtocol.fingerprint(pin)) }

    override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
        try {
            if (chain.size != 1) throw CertificateException("Expected one paired bridge certificate")
            val leaf = chain[0]
            val expected = pin.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
            val actual = MessageDigest.getInstance("SHA-256").digest(leaf.encoded)
            if (!MessageDigest.isEqual(expected,actual)) throw CertificateException("Bridge pin mismatch")
            leaf.checkValidity()
            leaf.verify(leaf.publicKey) // The bridge is explicitly self-signed and paired out of band.
            val ip = leaf.subjectAlternativeNames.orEmpty().any {
                it.size >= 2 && it[0] == 7 && it[1] == "127.0.0.1"
            }
            if (!ip) throw CertificateException("Expected loopback IP SAN")
            val eku = leaf.extendedKeyUsage
            if (eku != null && "1.3.6.1.5.5.7.3.1" !in eku) throw CertificateException("Not a TLS server certificate")
            val usage = leaf.keyUsage
            if (usage != null && (usage.isEmpty() || !usage[0])) throw CertificateException("Not a signing certificate")
            // Validate against exactly that paired leaf, not the broad platform CA set.
            val anchors = KeyStore.getInstance(KeyStore.getDefaultType()).apply {
                load(null,null)
                setCertificateEntry("paired-loopback-bridge",leaf)
            }
            val factory = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
            factory.init(anchors)
            val delegate = factory.trustManagers.filterIsInstance<X509TrustManager>().single()
            delegate.checkServerTrusted(chain,authType)
        } catch (e: CertificateException) { throw e }
        catch (e: Exception) { throw CertificateException("Paired TLS certificate validation failed",e) }
    }

    override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) {
        throw CertificateException("Client certificate trust is not supported")
    }
    override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
}

internal class PhoneDenied(val code: Int): Exception("Desktop refused the read or enrollment.")

internal object PinnedLoopback {
    enum class Route(val path: String) {
        PAIR("/api/phone/pair"), CHALLENGE("/api/phone/challenge"), EXECUTE("/api/phone/execute"),
        SYNC_CHALLENGE("/api/phone/sync/challenge"), SYNC_EXECUTE("/api/phone/sync/execute"),
        TASK_CHALLENGE("/api/phone/task/challenge"), TASK_EXECUTE("/api/phone/task/execute"),
        TASK_STATUS_CHALLENGE("/api/phone/task/status/challenge"), TASK_STATUS_EXECUTE("/api/phone/task/status/execute"),
        CHAT_CHALLENGE("/api/phone/chat/challenge"), CHAT_EXECUTE("/api/phone/chat/execute")
    }

    fun post(route: Route, pin: String, body: JSONObject,
             register: (HttpsURLConnection) -> Unit,
             unregister: (HttpsURLConnection) -> Unit,
             checkpoint: () -> Unit): JSONObject {
        val bytes = body.toString().toByteArray(Charsets.UTF_8)
        require(bytes.size <= 16000)
        val context = SSLContext.getInstance("TLSv1.2")
        context.init(null,arrayOf<TrustManager>(PinnedPhoneTrust(pin)),null)
        // Only this fixed HTTPS loopback origin and fixed paths. Never follow server redirects,
        // never use device proxy settings, never disable default HTTPS hostname verification.
        val connection = URL(PhoneProtocol.ENDPOINT + route.path).openConnection(Proxy.NO_PROXY) as HttpsURLConnection
        try {
            connection.sslSocketFactory = context.socketFactory
            connection.instanceFollowRedirects = false
            connection.requestMethod = "POST"
            connection.connectTimeout = 4500
            connection.readTimeout = 4500
            connection.useCaches = false
            connection.doOutput = true
            connection.setFixedLengthStreamingMode(bytes.size)
            connection.setRequestProperty("Content-Type","application/json")
            connection.setRequestProperty("Accept","application/json")
            connection.setRequestProperty("Connection","close")
            register(connection)
            checkpoint()
            connection.outputStream.use { it.write(bytes) }
            checkpoint()
            val status = connection.responseCode
            if (status != 200) throw PhoneDenied(status)
            require(connection.contentType.orEmpty().substringBefore(';').trim().equals("application/json",true))
            val content = ByteArrayOutputStream()
            connection.inputStream.use { source ->
                val buffer = ByteArray(4096)
                while (true) {
                    checkpoint()
                    val count = source.read(buffer)
                    if (count < 0) break
                    val maxResponse = if(route == Route.SYNC_EXECUTE) 512 * 1024 else 128 * 1024
                    require(content.size() + count <= maxResponse)
                    content.write(buffer,0,count)
                }
            }
            checkpoint()
            return JSONObject(content.toString(Charsets.UTF_8.name()))
        } finally {
            unregister(connection)
            connection.disconnect()
        }
    }
}
