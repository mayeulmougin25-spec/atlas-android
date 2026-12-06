package com.atlas.assistant

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.media.ExifInterface
import android.net.Uri
import android.provider.OpenableColumns
import android.util.Base64
import atlas.core.Attachment
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.zip.ZipFile

/** Un fichier choisi par l'utilisateur, copié dans l'appli. */
data class Picked(val name: String, val path: String, val mime: String) {
    val isImage get() = mime.startsWith("image/")
}

/** Prépare les photos et fichiers pour Claude. */
object Attachments {
    private const val MAX_BYTES = 25L * 1024 * 1024      // 25 Mo par fichier
    private const val MAX_PDF = 15L * 1024 * 1024
    private const val MAX_SIDE = 1568                     // taille idéale des images pour Claude
    private val TEXT_EXT = setOf("txt", "csv", "md", "json", "xml", "html", "htm", "log", "kt", "py",
        "js", "ts", "java", "c", "cpp", "h", "css", "yaml", "yml", "ini", "sql", "srt")

    /** Copie le fichier choisi dans l'appli (pour l'historique). Renvoie null si impossible. */
    fun copyIn(ctx: Context, uri: Uri): Picked? = runCatching {
        val cr = ctx.contentResolver
        var name = "fichier"
        var size = -1L
        cr.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { c ->
            if (c.moveToFirst()) {
                c.getString(0)?.let { name = it }
                if (!c.isNull(1)) size = c.getLong(1)
            }
        }
        if (size > MAX_BYTES) throw IllegalArgumentException("trop gros")
        val mime = cr.getType(uri) ?: guessMime(name)
        if (mime.startsWith("image/") && !name.contains('.')) name += ".jpg"
        val dir = File(ctx.filesDir, "envois").apply { mkdirs() }
        val safe = name.replace(Regex("[\\\\/:*?\"<>|]"), "_").takeLast(80)
        val out = File(dir, "${System.currentTimeMillis()}_$safe")
        cr.openInputStream(uri)!!.use { input -> out.outputStream().use { input.copyTo(it) } }
        if (out.length() > MAX_BYTES) { out.delete(); throw IllegalArgumentException("trop gros") }
        Picked(name, out.absolutePath, mime)
    }.getOrNull()

    private fun guessMime(name: String): String = when (name.substringAfterLast('.', "").lowercase()) {
        "jpg", "jpeg" -> "image/jpeg"; "png" -> "image/png"; "webp" -> "image/webp"; "gif" -> "image/gif"
        "heic", "heif" -> "image/heic"; "pdf" -> "application/pdf"
        else -> "application/octet-stream"
    }

    /** Transforme le fichier en pièce jointe pour Claude (à faire en arrière-plan). */
    fun toAttachment(p: Picked): Attachment {
        val file = File(p.path)
        val ext = p.name.substringAfterLast('.', "").lowercase()
        return try {
            when {
                p.isImage -> Attachment.Image(p.name, imageBase64(file), "image/jpeg")
                p.mime == "application/pdf" || ext == "pdf" ->
                    if (file.length() > MAX_PDF) note(p, "ce PDF est trop gros pour être lu (plus de 15 Mo)")
                    else Attachment.Pdf(p.name, Base64.encodeToString(file.readBytes(), Base64.NO_WRAP))
                ext == "docx" -> Attachment.Text(p.name, docxText(file))
                p.mime.startsWith("text/") || ext in TEXT_EXT ->
                    Attachment.Text(p.name, file.readText(Charsets.UTF_8).take(150_000))
                else -> note(p, "ce type de fichier (.$ext) ne peut pas être lu sur le téléphone. " +
                    "Propose de l'envoyer en PDF, en photo, ou depuis le PC")
            }
        } catch (e: Exception) {
            note(p, "le fichier n'a pas pu être lu (${e.javaClass.simpleName})")
        }
    }

    private fun note(p: Picked, why: String) = Attachment.Text(p.name, "[$why.]")

    /** Photo réduite, remise à l'endroit, en JPEG. */
    private fun imageBase64(file: File): String {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(file.path, bounds)
        var sample = 1
        while (maxOf(bounds.outWidth, bounds.outHeight) / (sample * 2) >= MAX_SIDE) sample *= 2
        var bmp = BitmapFactory.decodeFile(file.path, BitmapFactory.Options().apply { inSampleSize = sample })
            ?: throw IllegalArgumentException("image illisible")
        val scale = MAX_SIDE.toFloat() / maxOf(bmp.width, bmp.height)
        val m = Matrix()
        if (scale < 1f) m.postScale(scale, scale)
        val rotation = runCatching {
            when (ExifInterface(file.path).getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)) {
                ExifInterface.ORIENTATION_ROTATE_90 -> 90f
                ExifInterface.ORIENTATION_ROTATE_180 -> 180f
                ExifInterface.ORIENTATION_ROTATE_270 -> 270f
                else -> 0f
            }
        }.getOrDefault(0f)
        if (rotation != 0f) m.postRotate(rotation)
        if (!m.isIdentity) bmp = Bitmap.createBitmap(bmp, 0, 0, bmp.width, bmp.height, m, true)
        val out = ByteArrayOutputStream()
        bmp.compress(Bitmap.CompressFormat.JPEG, 85, out)
        return Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
    }

    /** Texte d'un document Word (.docx). */
    private fun docxText(file: File): String = ZipFile(file).use { zip ->
        val xml = zip.getInputStream(zip.getEntry("word/document.xml") ?: throw IllegalArgumentException("docx"))
            .bufferedReader().readText()
        xml.replace(Regex("</w:p>"), "\n").replace(Regex("<w:tab/>"), "\t").replace(Regex("<[^>]+>"), "")
            .replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", "\"").replace("&apos;", "'")
            .replace("&amp;", "&").take(150_000)
    }
}
