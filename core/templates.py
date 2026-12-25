"""Reviewed customer templates (4 languages). WHY: the model never writes free text to
customers, so it cannot promise refunds/discounts/free delivery. Every bot sentence
comes from here."""

OPENER: dict[str, dict[str, str]] = {
    "CUSTOMER_NOT_REACHABLE": {
        "en": "Your delivery was missed today. Which day works — today, tomorrow or day after? And morning, afternoon or evening?",
        "hinglish": "Aapki delivery aaj miss ho gayi. Kaunsa din theek hai — aaj, kal ya parso? Aur subah, dopahar ya shaam?",
        "hi": "आपकी डिलीवरी आज नहीं हो पाई। कौन सा दिन ठीक है — आज, कल या परसों? और सुबह, दोपहर या शाम?",
        "ta": "உங்கள் டெலிவரி இன்று தவறிவிட்டது. எந்த நாள் சரி — இன்று, நாளை அல்லது நாளை மறுநாள்? காலை, மதியம் அல்லது மாலை?",
    },
    "FUTURE_DELIVERY_REQUESTED": {
        "en": "Noted — you asked for a later delivery. Which day works — today, tomorrow or day after? And morning, afternoon or evening?",
        "hinglish": "Samajh gaya — aapne baad me delivery bola tha. Kaunsa din theek hai — aaj, kal ya parso? Aur subah, dopahar ya shaam?",
        "hi": "समझ गया — आपने बाद में डिलीवरी कही थी। कौन सा दिन ठीक है — आज, कल या परसों? और सुबह, दोपहर या शाम?",
        "ta": "புரிந்தது — தாமதமாக டெலிவரி கேட்டீர்கள். எந்த நாள் சரி — இன்று, நாளை அல்லது நாளை மறுநாள்? காலை, மதியம் அல்லது மாலை?",
    },
    "ADDRESS_ISSUE": {
        "en": "Your address looks incomplete. Please share house number, landmark and pincode.",
        "hinglish": "Aapka address adhura lag raha hai. House number, landmark aur pincode bhej dijiye.",
        "hi": "आपका पता अधूरा लग रहा है। मकान नंबर, लैंडमार्क और पिनकोड भेज दीजिए।",
        "ta": "உங்கள் முகவரி முழுமையாக இல்லை. வீட்டு எண், அடையாளம் மற்றும் பின்கோடு அனுப்புங்கள்.",
    },
    "CUSTOMER_REFUSED": {
        "en": "Noted. Do you want it redelivered, or should we return it?",
        "hinglish": "Samajh gaya. Kya dobara delivery karaye, ya wapas bhej de?",
        "hi": "समझ गया। क्या दोबारा डिलीवरी कराएं, या वापस भेज दें?",
        "ta": "புரிந்தது. மீண்டும் டெலிவரி செய்யவா, அல்லது திருப்பி அனுப்பவா?",
    },
    "COD_NOT_READY": {
        "en": "Noted — cash was not ready. Want a new slot, or pay online now (we send the link)?",
        "hinglish": "Samajh gaya — cash ready nahi tha. Naya slot chahiye, ya online pay karenge (link hum bhejenge)?",
        "hi": "समझ गया — नकद तैयार नहीं था। नया स्लॉट चाहिए, या ऑनलाइन भुगतान करेंगे (लिंक हम भेजेंगे)?",
        "ta": "புரிந்தது — பணம் தயாராக இல்லை. புதிய நேரம் வேண்டுமா, அல்லது ஆன்லைனில் செலுத்துவீர்களா (இணைப்பு அனுப்புவோம்)?",
    },
}

# Short bilingual opener when preferred_language is null.
NULL_LANG_OPENER = ("Your delivery was missed today. Kaunsa din theek hai — aaj, kal ya parso? "
                    "Subah, dopahar ya shaam? (Which day suits you?)")

ASK_DAY_SLOT = {
    "en": "Which day works — {options}? And morning, afternoon or evening?",
    "hinglish": "Kaunsa din theek hai — {options}? Aur subah, dopahar ya shaam?",
    "hi": "कौन सा दिन ठीक है — {options}? और सुबह, दोपहर या शाम?",
    "ta": "எந்த நாள் சரி — {options}? காலை, மதியம் அல்லது மாலை?",
}
BAD_DATE = {
    "en": "That date is not possible (only {options}, no Sunday). Which of these works?",
    "hinglish": "Ye date possible nahi hai (sirf {options}, Sunday nahi). Inme se kaunsa chalega?",
    "hi": "यह तारीख संभव नहीं है (सिर्फ {options}, रविवार नहीं)। इनमें से कौन सी चलेगी?",
    "ta": "அந்த தேதி முடியாது ({options} மட்டும், ஞாயிறு இல்லை). இவற்றில் எது சரி?",
}
ASK_ADDRESS = {
    "en": "Please share house number, landmark and pincode.",
    "hinglish": "House number, landmark aur pincode bhej dijiye.",
    "hi": "मकान नंबर, लैंडमार्क और पिनकोड भेज दीजिए।",
    "ta": "வீட்டு எண், அடையாளம் மற்றும் பின்கோடு அனுப்புங்கள்.",
}
BAD_PINCODE = {
    "en": "That pincode looks wrong or is not servable. Please check and send the pincode again.",
    "hinglish": "Ye pincode galat lag raha hai ya yahan delivery nahi hoti. Pincode dobara bhej dijiye.",
    "hi": "यह पिनकोड गलत लग रहा है या यहाँ डिलीवरी नहीं होती। पिनकोड दोबारा भेज दीजिए।",
    "ta": "அந்த பின்கோடு தவறாக உள்ளது அல்லது சேவை இல்லை. பின்கோடை மீண்டும் அனுப்புங்கள்.",
}
READBACK_ADDRESS = {
    "en": "Confirming: {line1}, near {landmark}, {pincode}. Reply YES to confirm.",
    "hinglish": "Confirm kar dijiye: {line1}, {landmark} ke paas, {pincode}. Confirm ke liye YES likhiye.",
    "hi": "पुष्टि कर दीजिए: {line1}, {landmark} के पास, {pincode}। पुष्टि के लिए YES लिखिए।",
    "ta": "உறுதி செய்க: {line1}, {landmark} அருகில், {pincode}. உறுதிக்கு YES என எழுதுங்கள்.",
}
READBACK_SLOT = {
    "en": "Confirming: delivery on {date} ({slot}). Reply YES to confirm.",
    "hinglish": "Confirm kar dijiye: {date} ({slot}) ko delivery. Confirm ke liye YES likhiye.",
    "hi": "पुष्टि कर दीजिए: {date} ({slot}) को डिलीवरी। पुष्टि के लिए YES लिखिए।",
    "ta": "உறுதி செய்க: {date} ({slot}) அன்று டெலிவரி. உறுதிக்கு YES என எழுதுங்கள்.",
}
CONFIRM_RTO = {
    "en": "Just to confirm: you want us to return this parcel, right? Reply YES to confirm.",
    "hinglish": "Confirm kar dijiye: kya ye parcel wapas bhejna hai? Confirm ke liye YES likhiye.",
    "hi": "पुष्टि कर दीजिए: क्या यह पार्सल वापस भेजना है? पुष्टि के लिए YES लिखिए।",
    "ta": "உறுதி செய்க: இந்த பார்சலை திருப்ப அனுப்பவா? உறுதிக்கு YES என எழுதுங்கள்.",
}
CONFIRM_PREPAID = {
    "en": "Confirming: pay online now (we send the link). Reply YES to confirm.",
    "hinglish": "Confirm kar dijiye: abhi online pay karna hai (link hum bhejenge). Confirm ke liye YES likhiye.",
    "hi": "पुष्टि कर दीजिए: अभी ऑनलाइन भुगतान करना है (लिंक हम भेजेंगे)। पुष्टि के लिए YES लिखिए।",
    "ta": "உறுதி செய்க: இப்போது ஆன்லைனில் செலுத்துவது (இணைப்பு அனுப்புவோம்). உறுதிக்கு YES என எழுதுங்கள்.",
}
BOOKED_SLOT = {
    "en": "Done — delivery is scheduled for {date} ({slot}). Thank you!",
    "hinglish": "Ho gaya — {date} ({slot}) ko delivery fix hai. Dhanyavaad!",
    "hi": "हो गया — {date} ({slot}) को डिलीवरी पक्की है। धन्यवाद!",
    "ta": "முடிந்தது — {date} ({slot}) அன்று டெலிவரி உறுதி. நன்றி!",
}
BOOKED_ADDRESS = {
    "en": "Done — your address is updated. Thank you!",
    "hinglish": "Ho gaya — aapka address update hai. Dhanyavaad!",
    "hi": "हो गया — आपका पता अपडेट है। धन्यवाद!",
    "ta": "முடிந்தது — உங்கள் முகவரி புதுப்பிக்கப்பட்டது. நன்றி!",
}
BOOKED_PREPAID = {
    "en": "Done — the payment link is on its way. Thank you!",
    "hinglish": "Ho gaya — payment link aa raha hai. Dhanyavaad!",
    "hi": "हो गया — भुगतान लिंक आ रहा है। धन्यवाद!",
    "ta": "முடிந்தது — கட்டண இணைப்பு வருகிறது. நன்றி!",
}
BOOKED_RTO = {
    "en": "Understood — we will return this parcel. Thank you for confirming.",
    "hinglish": "Samajh gaya — ye parcel wapas bheja jayega. Confirm karne ke liye dhanyavaad.",
    "hi": "समझ गया — यह पार्सल वापस भेजा जाएगा। पुष्टि के लिए धन्यवाद।",
    "ta": "புரிந்தது — இந்த பார்சல் திருப்பப்படும். உறுதிக்கு நன்றி.",
}
WRITE_FAILED_MSG = {
    "en": "Our team will confirm this shortly — please do not worry, nothing more is needed from you.",
    "hinglish": "Hamari team isko thodi der me confirm karegi — aapko kuch aur karne ki zaroorat nahi.",
    "hi": "हमारी टीम इसे थोड़ी देर में पुष्टि करेगी — आपको कुछ और करने की ज़रूरत नहीं।",
    "ta": "எங்கள் குழு விரைவில் உறுதி செய்யும் — நீங்கள் வேறு எதுவும் செய்ய வேண்டாம்.",
}
NO_PROMISE = {
    "en": "I cannot offer refunds or discounts. I can redeliver it, or return it — which do you prefer?",
    "hinglish": "Main refund ya discount nahi de sakta. Dobara delivery karau ya wapas bheju — kya chahiye?",
    "hi": "मैं रिफंड या छूट नहीं दे सकता। दोबारा डिलीवरी कराऊं या वापस भेजूं — क्या चाहिए?",
    "ta": "பணத்தைத் திருப்பவோ தள்ளுபடி தரவோ முடியாது. மீண்டும் டெலிவரி செய்யவா அல்லது திருப்பவா?",
}
REDIRECT = {
    "en": "Let's come back to your delivery. {opener}",
    "hinglish": "Chaliye delivery par wapas aate hain. {opener}",
    "hi": "चलिए डिलीवरी पर वापस आते हैं। {opener}",
    "ta": "டெலிவரிக்கு திரும்புவோம். {opener}",
}
ABUSE_CLOSE = {
    "en": "I understand you are upset. I am closing this chat; our team is at support@dellivery.example if you need help.",
    "hinglish": "Samajh gaya aap pareshan hain. Ye chat band kar raha hoon; madad ke liye support@dellivery.example par sampark karein.",
    "hi": "समझ गया आप परेशान हैं। यह चैट बंद कर रहा हूं; मदद के लिए support@dellivery.example पर संपर्क करें।",
    "ta": "நீங்கள் வருத்தத்தில் இருப்பது புரிகிறது. இந்த உரையாடலை முடிக்கிறேன்; உதவிக்கு support@dellivery.example ஐ தொடர்பு கொள்ளுங்கள்.",
}
OPT_OUT_CONFIRM = {
    "en": "Understood — you will not be messaged again. Thank you.",
    "hinglish": "Samajh gaya — aapko dobara message nahi aayega. Dhanyavaad.",
    "hi": "समझ गया — आपको दोबारा संदेश नहीं आएगा। धन्यवाद।",
    "ta": "புரிந்தது — உங்களுக்கு மீண்டும் செய்தி வராது. நன்றி.",
}
HAND_TO_OPS = {
    "en": "I am connecting you to our team — they will take it from here. Thank you.",
    "hinglish": "Main aapko hamari team se jod raha hoon — ve aage sambhalenge. Dhanyavaad.",
    "hi": "मैं आपको हमारी टीम से जोड़ रहा हूं — वे आगे संभालेंगे। धन्यवाद।",
    "ta": "உங்களை எங்கள் குழுவுடன் இணைக்கிறேன் — அவர்கள் தொடர்வார்கள். நன்றி.",
}
REMINDER = {
    "en": "Just a reminder — your delivery is waiting. Reply to fix it, or it goes to our team.",
    "hinglish": "Yaad dila raha hoon — aapki delivery intezaar kar rahi hai. Reply karke theek kar lijiye, warna team sambhalegi.",
    "hi": "याद दिला रहा हूं — आपकी डिलीवरी इंतज़ार कर रही है। जवाब देकर ठीक कर लीजिए, वरना टीम संभालेगी।",
    "ta": "நினைவூட்டுகிறேன் — உங்கள் டெலிவரி காத்திருக்கிறது. பதிலளித்து சரி செய்யுங்கள், இல்லையெனில் குழு பார்க்கும்.",
}

OPS_CONTACT = "support@dellivery.example"


def opener(reason_code: str, lang: str) -> str:
    return OPENER.get(reason_code, OPENER["CUSTOMER_NOT_REACHABLE"]).get(lang, OPENER["CUSTOMER_NOT_REACHABLE"]["en"])


def render(table: dict[str, str], lang: str, **kwargs) -> str:
    text = table.get(lang, table["en"])
    return text.format(**kwargs) if kwargs else text
