package com.aman.personalagent.ai

/** Fixed, non-sensitive, review-only acknowledgment. Never repeats dictated content. */
internal object VoiceReview {
    fun reply(language: ReplyLanguage, supported: Boolean): String = when(language) {
        ReplyLanguage.ENGLISH -> if(supported) "I have a local action for your review. Nothing has run yet." else "This request needs a different action. Nothing has run."
        ReplyLanguage.HINDI -> if(supported) "आपके समीक्षा के लिए कार्य तैयार है। अभी कुछ नहीं किया।" else "इस अनुरोध के लिए दूसरा कार्य चाहिए। अभी कुछ नहीं किया।"
        ReplyLanguage.HINGLISH -> if(supported) "Local action review ke liye ready hai. Abhi execute nahi hua." else "Is request ke liye doosra action chahiye. Abhi execute nahi hua."
    }
}
