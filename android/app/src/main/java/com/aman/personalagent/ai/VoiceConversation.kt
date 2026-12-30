package com.aman.personalagent.ai

import java.text.DateFormat
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** Pure finite-session state; only the foreground Activity holds a live ticket. */
internal class VoiceConversationGate {
    private enum class Stage { LISTEN, SPEAK, GAP }
    private var sequence=0L
    private var ticket: Long?=null
    private var began=0L
    private var deadline=0L
    private var stage=Stage.LISTEN
    var turns=0
        private set
    fun begin(now: Long, consent: Boolean): Long? {
        if(!consent || ticket!=null || now<0 || now>Long.MAX_VALUE-MAX_MILLIS) return null
        sequence++
        ticket=sequence
        began=now
        deadline=now+MAX_MILLIS
        turns=0
        stage=Stage.LISTEN
        return ticket
    }
    fun owns(id: Long): Boolean = ticket==id
    fun current(id: Long,now: Long): Boolean = owns(id) && now>=began && now<deadline
    fun acceptInput(id: Long,now: Long): Boolean {
        if(!current(id,now) || stage!=Stage.LISTEN || turns>=MAX_TURNS) return false
        turns++
        stage=Stage.SPEAK
        return true
    }
    fun speechDone(id: Long,now: Long,success: Boolean): Boolean {
        if(!owns(id) || stage!=Stage.SPEAK) return false
        if(!current(id,now) || !success || turns>=MAX_TURNS) { cancel();return false }
        stage=Stage.GAP
        return true
    }
    fun next(id:Long,now:Long): Boolean {
        if(!current(id,now) || stage!=Stage.GAP || turns>=MAX_TURNS) return false
        stage=Stage.LISTEN
        return true
    }
    fun cancel() { ticket=null;stage=Stage.LISTEN }
    companion object {
        const val MAX_TURNS=3
        const val MAX_MILLIS=90_000L
    }
}

/** Read-only, deterministic local answers; no voice input is sent to a model or remote tool. */
internal object LocalVoiceConversation {
    fun reply(input: String,language: ReplyLanguage,at: Date,previous:String?): String? {
        if(input.length !in 1..500 || DraftAssistant.isSensitive(input)) return null
        val request=input.trim().lowercase(Locale.ROOT).replace(Regex("[.!?]+$"),"")
        val local=if(language==ReplyLanguage.HINDI) Locale.forLanguageTag("hi-IN") else Locale.forLanguageTag("en-IN")
        fun say(en:String,hi:String,mix:String)=when(language) {
            ReplyLanguage.ENGLISH->en
            ReplyLanguage.HINDI->hi
            ReplyLanguage.HINGLISH->mix
        }
        val response=when(request) {
            "what time is it","time","current time","time batao","samay batao","\u0938\u092e\u092f \u092c\u0924\u093e\u0913" ->
                say("Local time is ","\u0938\u094d\u0925\u093e\u0928\u0940\u092f \u0938\u092e\u092f ","Abhi local time hai ")+
                    DateFormat.getTimeInstance(DateFormat.SHORT,local).format(at)
            "what is the date","date","today's date","date batao","aaj ki date","\u0906\u091c \u0915\u0940 \u0924\u093e\u0930\u0940\u0916" ->
                say("Today is ","\u0906\u091c ","Aaj hai ")+SimpleDateFormat("EEEE, d MMMM",local).format(at)
            "help","what can you do","kya kar sakte ho","madad","\u092e\u0926\u0926" ->
                say("I can answer local time, date and session help. Ask for a task to review it on screen.",
                    "\u092e\u0948\u0902 \u0938\u092e\u092f, \u0924\u093e\u0930\u0940\u0916 \u0914\u0930 \u092e\u0926\u0926 \u092c\u0924\u093e \u0938\u0915\u0924\u093e \u0939\u0942\u0901\u0964",
                    "Main local time, date aur session help bata sakta hoon. Task ko screen par review karo.")
            "status","session status","voice status","status batao","\u0938\u094d\u0925\u093f\u0924\u093f" ->
                say("This is a limited foreground session. No messages, calls or tasks are sent automatically.",
                    "\u092f\u0939 \u0938\u0940\u092e\u093f\u0924 \u0938\u0924\u094d\u0930 \u0939\u0948\u0964 \u0915\u094b\u0908 \u0915\u0949\u0932 \u092f\u093e \u0938\u0902\u0926\u0947\u0936 \u0928\u0939\u0940\u0902 \u092d\u0947\u091c\u093e \u0917\u092f\u093e\u0964",
                    "Ye limited foreground session hai. Koi call ya message automatic nahi hoga.")
            "repeat","repeat that","again","dobara bolo","\u092b\u093f\u0930 \u092c\u094b\u0932\u094b" ->
                previous ?: say("There is no previous answer in this session.","\u0915\u094b\u0908 \u092a\u093f\u091b\u0932\u093e \u0909\u0924\u094d\u0924\u0930 \u0928\u0939\u0940\u0902 \u0939\u0948\u0964","Is session mein pichla answer nahi hai.")
            else -> null
        }
        return response?.takeIf { it.length in 1..500 && !DraftAssistant.isSensitive(it) }
    }
}
