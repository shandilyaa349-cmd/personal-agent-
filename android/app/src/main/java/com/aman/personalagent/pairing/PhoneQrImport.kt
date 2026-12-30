package com.aman.personalagent.pairing

import android.content.ContentResolver
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import com.google.zxing.BinaryBitmap
import com.google.zxing.RGBLuminanceSource
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.qrcode.QRCodeReader
import java.io.ByteArrayOutputStream

/** Decode one owner-selected QR image, on device, without camera or broad file permissions. */
internal object PhoneQrImport {
    private const val MAX_BYTES = 2 * 1024 * 1024
    private const val MAX_SIDE = 1600
    private const val MAX_PIXELS = 2_560_000
    private fun allowed(w: Int,h: Int): Boolean = w in 1..MAX_SIDE && h in 1..MAX_SIDE && w.toLong()*h <= MAX_PIXELS

    fun decodePixels(w: Int,h: Int,pixels: IntArray): String {
        require(allowed(w,h) && pixels.size == w*h)
        val qr = QRCodeReader().decode(BinaryBitmap(HybridBinarizer(RGBLuminanceSource(w,h,pixels))))
        return qr.text.also { require(it.length in 1..12000) }
    }

    fun read(resolver: ContentResolver,uri: Uri): String {
        require(uri.scheme == "content")
        val output = ByteArrayOutputStream()
        requireNotNull(resolver.openInputStream(uri)).use { source ->
            val buffer = ByteArray(4096)
            while (true) {
                val n = source.read(buffer)
                if (n < 0) break
                require(output.size()+n <= MAX_BYTES)
                output.write(buffer,0,n)
            }
        }
        val bytes = output.toByteArray()
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds=true }
        BitmapFactory.decodeByteArray(bytes,0,bytes.size,bounds)
        require(allowed(bounds.outWidth,bounds.outHeight))
        val bitmap = requireNotNull(BitmapFactory.decodeByteArray(bytes,0,bytes.size,BitmapFactory.Options().apply {
            inPreferredConfig=Bitmap.Config.ARGB_8888
        }))
        try {
            require(allowed(bitmap.width,bitmap.height))
            val pixels=IntArray(bitmap.width*bitmap.height)
            bitmap.getPixels(pixels,0,bitmap.width,0,0,bitmap.width,bitmap.height)
            return decodePixels(bitmap.width,bitmap.height,pixels)
        } finally { bitmap.recycle() }
    }
}
