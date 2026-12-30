package com.aman.personalagent.memory

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import androidx.room.*
import com.aman.personalagent.ai.DraftAssistant
import com.aman.personalagent.ai.MessagePriority
import com.aman.personalagent.notifications.PendingMessage
import kotlinx.coroutines.flow.Flow
import org.json.JSONObject
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

@Entity(tableName = "memory")
data class MemoryRecord(
    @PrimaryKey val id: String,
    val conversationId: String,
    val recordedAt: Long,
    val encrypted: ByteArray,
    val nonce: ByteArray,
    val highPriority: Boolean
)

@Entity(tableName = "reminders")
data class ReminderRecord(
    @PrimaryKey val id: String,
    val dueAt: Long,
    val encrypted: ByteArray,
    val nonce: ByteArray,
    val done: Boolean = false
)

@Entity(tableName = "agent_entries")
data class AgentEntry(@PrimaryKey val id: String, val kind: String, val createdAt: Long, val encrypted: ByteArray, val nonce: ByteArray, val done: Boolean = false)

@Dao interface MemoryDao {
    @Insert suspend fun addEntry(row: AgentEntry)
    @Insert suspend fun addEntries(rows: List<AgentEntry>)
    @Query("SELECT * FROM agent_entries ORDER BY createdAt DESC LIMIT 200") fun entries(): Flow<List<AgentEntry>>
    @Query("UPDATE agent_entries SET done=1 WHERE id=:id") suspend fun completeEntry(id:String)
    @Query("DELETE FROM agent_entries WHERE id=:id") suspend fun deleteEntry(id:String)
    @Query("DELETE FROM agent_entries") suspend fun clearEntries()

    @Insert(onConflict = OnConflictStrategy.IGNORE)
    suspend fun insert(message: MemoryRecord)
    @Query("SELECT * FROM memory ORDER BY recordedAt DESC LIMIT 200")
    fun recent(): Flow<List<MemoryRecord>>
    @Query("SELECT * FROM memory WHERE conversationId = :id ORDER BY recordedAt DESC LIMIT 8")
    suspend fun context(id: String): List<MemoryRecord>
    @Query("SELECT COUNT(*) FROM memory WHERE recordedAt >= :since")
    suspend fun count(since: Long): Int
    @Query("SELECT COUNT(*) FROM memory WHERE highPriority = 1 AND recordedAt >= :since")
    suspend fun priorityCount(since: Long): Int
    @Query("DELETE FROM memory WHERE recordedAt < :before")
    suspend fun expire(before: Long)
    @Query("DELETE FROM memory WHERE conversationId = :id")
    suspend fun clearConversation(id: String)
    @Query("DELETE FROM memory") suspend fun clear()
    @Insert(onConflict = OnConflictStrategy.ABORT) suspend fun addReminder(row: ReminderRecord)
    @Query("SELECT * FROM reminders ORDER BY dueAt DESC LIMIT 100") fun reminders(): Flow<List<ReminderRecord>>
    @Query("UPDATE reminders SET done = 1 WHERE id = :id") suspend fun completeReminder(id: String)
    @Query("DELETE FROM reminders") suspend fun clearReminders()
    @Query("DELETE FROM reminders WHERE id=:id") suspend fun deleteReminder(id:String)
    @Query("SELECT * FROM reminders WHERE id = :id LIMIT 1") suspend fun getReminder(id: String): ReminderRecord?
}

@Database(entities = [MemoryRecord::class, ReminderRecord::class, AgentEntry::class], version = 1, exportSchema = true)
abstract class MemoryDatabase : RoomDatabase() { abstract fun dao(): MemoryDao }

data class Ciphertext(val bytes: ByteArray, val nonce: ByteArray)
object MemoryCrypto {
    private const val ALIAS = "comm-memory-aes-v1"
    @Synchronized private fun key(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256).setRandomizedEncryptionRequired(true).build())
        return generator.generateKey()
    }
    fun encrypt(value: String, id: String): Ciphertext {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        cipher.updateAAD(id.toByteArray(Charsets.UTF_8))
        return Ciphertext(cipher.doFinal(value.toByteArray(Charsets.UTF_8)), cipher.iv)
    }
    fun decrypt(bytes: ByteArray, nonce: ByteArray, id: String): String {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, nonce))
        cipher.updateAAD(id.toByteArray(Charsets.UTF_8))
        return cipher.doFinal(bytes).toString(Charsets.UTF_8)
    }
}
object LocalMemory {
    private const val DAY = 86_400_000L
    @Volatile private var db: MemoryDatabase? = null
    private val writeMutex = kotlinx.coroutines.sync.Mutex()
    private fun database(context: Context): MemoryDatabase = db ?: synchronized(this) {
        db ?: Room.databaseBuilder(context.applicationContext, MemoryDatabase::class.java, "communication-memory.db")
            .build().also { db = it }
    }
    fun dao(context: Context) = database(context).dao()
    fun enabled(context: Context) = context.getSharedPreferences("memory_consent", Context.MODE_PRIVATE).getBoolean("enabled", false)
    fun setEnabled(context: Context, enabled: Boolean) {
        context.getSharedPreferences("memory_consent", Context.MODE_PRIVATE).edit().putBoolean("enabled", enabled).commit()
    }
    suspend fun save(context: Context, m: PendingMessage) {
        writeMutex.lock()
        try {
            if (!enabled(context) || !m.allowed || !com.aman.personalagent.notifications.NotificationBridge.isEnabled(context) ||
                !com.aman.personalagent.notifications.NotificationBridge.isConversationAllowed(context, m.conversationId) ||
                DraftAssistant.isSensitive(m.text) || DraftAssistant.isSensitive(m.title)) return
            val assessment = DraftAssistant.assess(m.text, m.title)
            if (assessment.sensitive) return
            val safe = JSONObject().put("sender", m.title).put("text", m.text).toString()
            val c = MemoryCrypto.encrypt(safe, m.id)
            val dao = dao(context)
            dao.insert(MemoryRecord(m.id, m.conversationId, m.postedAt, c.bytes, c.nonce, assessment.priority == MessagePriority.HIGH))
            dao.expire(System.currentTimeMillis() - 30 * DAY)
        } finally { writeMutex.unlock() }
    }
    suspend fun clear(context: Context) {
        writeMutex.lock()
        try { dao(context).clear(); dao(context).clearReminders(); dao(context).clearEntries() } finally { writeMutex.unlock() }
    }
    suspend fun clearConversation(context: Context, id: String) {
        writeMutex.lock()
        try { dao(context).clearConversation(id) } finally { writeMutex.unlock() }
    }
    suspend fun recentContext(context: Context, id: String): List<String> {
        if (!enabled(context)) return emptyList()
        return dao(context).context(id).reversed().mapNotNull {
            runCatching { JSONObject(MemoryCrypto.decrypt(it.encrypted, it.nonce, it.id)).getString("text") }.getOrNull()
        }
    }
    suspend fun summary(context: Context): Pair<Int, Int> {
        val since = System.currentTimeMillis() - DAY
        val dao = dao(context)
        dao.expire(System.currentTimeMillis() - 30 * DAY)
        return dao.count(since) to dao.priorityCount(since)
    }
}
