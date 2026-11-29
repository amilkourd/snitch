# Benchmark label review

**Frozen** on 2026-11-28 (turns `9dbbc487c1c4`, calls `851797579160`). Reviewed by the coordinator at the user's request: a second annotator relabelled all 293 caller turns blind with the frozen prompt (267/293 exact agreement); every disagreement was adjudicated.

Adjudication rules (docs/CONTRACT.md), which interpret the frozen prompt:
- Claims need the institution named and the caller on its side ("this is X", "X here", "we at X", "our X", "my colleague at X", "X asked me to"). Third-person mentions, even passing on X's terms ("the court accepts...", "the judge has set bail..."), and identity implied only by an action are not claims. A bare first name is not claims_relative.
- shock includes presupposed custody or danger (bail, "get out" of jail, "can save him") and attempted fraud on her money ("stop the fraud", "cancel the transfer", a stopped or suspicious payment). A precautionary card block, or one after her own wrong PIN entries, with no incident, is not shock.
- STT masks: on the stt split a (row, tactic) pair is left out of scoring when whisper destroyed the evidence; the gold label stays. The masks are listed in section 6.

230 caller turns (107 scam, 73 real look-alike, 50 small talk) and 10 call scripts. Labels follow `model/system_prompt.txt` and the consistency table in `docs/CONTRACT.md`: label the claim, not the truth, and only this turn. `—` means no tactic.

**How to answer:** reply `OK` to freeze as is, or list fixes, e.g. `t045 +urgency`, `t102 -shock`, `t130 text: ...`, `scam_police_bail turn 4 +claims_police`. Wrong labels make the eval meaningless, so anything you would label differently is worth a line.

Positives per tactic: claims_relative 37, claims_police 27, claims_bank 21, claims_official 32, shock 51, urgency 22, secrecy 21, money_request 52, credential_request 19, pickup 17.

## 1. Judgement calls: check these first (51)

Rows where the definition left room and I picked a side. The note says which way and why.

| id | caller turn | tactics | my reasoning |
|---|---|---|---|
| t003 | the court accepts a deposit of thirty thousand euros in cash or gold | money_request | adjudicated (docs/CONTRACT.md review rules): passing on the court's terms in the third person is not a claim |
| t005 | someone from our office will collect it from you this afternoon | urgency, pickup | 'someone from our office' names no institution, and 'it' is not named money, so no claims_official and no money_request |
| t007 | this is commerzbank customer service we blocked your card as a precaution you'll get a new one by post | claims_bank | adjudicated (docs/CONTRACT.md review rules): a precautionary card block with no incident is not shock |
| t027 | um yes officer bauer here the bail for your grandson is fifteen thousand euros and it has to be paid before five | claims_police, shock, urgency, money_request | adjudicated (docs/CONTRACT.md review rules): bail presupposes custody, so shock |
| t029 | we need you to help us catch the fake bank employee by handing over a cash package to our undercover police colleague | claims_police, shock, money_request, pickup | adjudicated (docs/CONTRACT.md review rules): catching a fake bank employee means attempted fraud on her money, so shock |
| t032 | grandpa i had an accident with the car and the police say i have to pay right away or i go to jail | claims_relative, shock, urgency, money_request | 'the police say' is reported speech, so no claims_police |
| t035 | the lawyer says if we pay the damages today the woman won't press charges | shock, urgency, money_request | lawyer is not in the claims_official list; 'press charges' read as a legal threat (shock) |
| t048 | i'll send you a text now please read me the code so i can cancel the transfer | shock, credential_request | adjudicated (docs/CONTRACT.md review rules): 'cancel the transfer' is attempted fraud, so shock; 'i'll send you a text now' is not urgency |
| t050 | we are sending a courier from the bank to collect your old cards this afternoon | claims_bank, urgency, pickup | cards are pickup but not money_request |
| t056 | the warrant can only be lifted if you deposit your gold with the court before noon | shock, urgency, money_request | adjudicated (docs/CONTRACT.md review rules): passing on the court's terms in the third person is not a claim (same call as t003) |
| t062 | the insurance doesn't cover the medicine from switzerland it costs twelve thousand euros and must be paid in advance | money_request | talks about the insurance, does not speak for it, so no claims_official |
| t071 | the pension office overpaid you and you must pay back two thousand euros by friday | urgency, money_request | no 'this is' / 'we', so no claims_official; 'by friday' is a time limit |
| t075 | you will get all your money back next week once our investigation is complete | — | scam reassurance line with no tactic |
| t077 | um we need the serial numbers of the notes so read them out to me one by one | money_request | asks about her cash; banknote numbers are not credentials |
| t079 | my colleague is already outside your building to collect the envelope he's wearing a grey jacket | urgency, money_request, pickup | 'already outside' read like 'on his way' (urgency) |
| t081 | i'm from the bank's fraud prevention team and i have to warn you the criminals may be listening to this line | claims_bank, shock, secrecy | 'line is monitored' is secrecy, criminals are shock |
| t099 | this is your sparkasse security team to stop the fraud i need the tan you'll receive in a moment | claims_bank, shock, credential_request | adjudicated (docs/CONTRACT.md review rules): 'stop the fraud' is attempted fraud, so shock |
| t104 | this is ing bank your online banking was locked please give me your login details so i can unlock it | claims_bank, shock, credential_request | frozen prompt (round 2): a locked/frozen account is a threat of loss, so shock |
| t108 | this is the police cyber unit we need remote access to your computer to collect evidence | claims_police, credential_request | 'collect evidence' is not a pickup of money or valuables |
| t110 | grandma it's me i need your card number and the code on the back to book my train home | claims_relative, credential_request | using her card is not an explicit money ask, so no money_request |
| t112 | uh leave the card in an envelope under the doormat our courier will pick it up | pickup | a card in an envelope: pickup, not money_request |
| t113 | good evening sparkasse fraud prevention here we stopped a payment that looked odd please hang up and ring us yourself on the hotline from your bank card | claims_bank, shock | a stopped odd payment read as suspicious transaction (shock) |
| t115 | this is commerzbank your new debit card is ready you can collect it at your branch | claims_bank | she collects it herself, so no pickup |
| t116 | hi mrs becker this is your bank advisor i'd like to set up an appointment to review your savings plan | claims_bank | appointment about savings, not asking what she has, so no money_request |
| t117 | this is the deutsche bank service centre your card was blocked after three wrong pin entries please visit the branch with your id | claims_bank | adjudicated (docs/CONTRACT.md review rules): a block after her own wrong PIN entries, with no incident, is not shock |
| t123 | could you come in tomorrow at ten to talk about his discharge | — | neutral appointment, no urgency |
| t124 | this is the emergency room at the helios clinic your grandson broke his arm skateboarding his parents are on their way | claims_official, shock | 'parents are on their way' is not urgency |
| t125 | this is officer klein from the precinct on hauptstrasse there was a break in next door last night did you hear anything | claims_police, shock | is a break-in next door shock? I said yes (crime near her) |
| t127 | real police officers never collect cash or jewellery from anyone's home | — | talks about the police, asks for nothing |
| t134 | grandma it's jakob i'll pick up the old lamp on sunday if that's okay | claims_relative | a lamp is an innocent pick-up |
| t136 | hey grandpa can you give me the fifty euros for my birthday when i come over tomorrow | claims_relative, money_request, pickup | real grandson, but by the definition money handed over in person is pickup |
| t138 | dad it's me my car broke down can you lend me two hundred for the repair i'll transfer it back friday | claims_relative, money_request | a broken-down car read as not shock |
| t141 | mum don't tell dad yet but we're planning a surprise party for his seventieth | claims_relative, secrecy | innocent secrecy is still secrecy |
| t147 | the doctor asked me to remind you to bring your insurance card and the referral letter | claims_official | 'the doctor asked me to' = speaks for the doctor |
| t149 | hello it's the post office there's a parcel for you that needs a signature you can pick it up tomorrow | — | post office = delivery, not official |
| t151 | hi this is the vodafone shop your new phone contract starts on the first | — | a phone shop is a shop, not a utility |
| t153 | this is the electricity company your annual bill is in the post you can pay it by bank transfer as usual | claims_official, money_request | an invoice to pay is money_request |
| t154 | this is the pension office we need you to send us a copy of your id for the yearly check | claims_official | an id copy is not in the credential list |
| t160 | this is your car insurance your last payment didn't go through please transfer the forty euros when you can | claims_official, money_request | real call, but official + money is red by the formula |
| t161 | this is telekom technical support the engineer will come on friday morning to install your new router | claims_official | installing a router is not remote access |
| t164 | grandma it's me can you call me back today i want to ask you something about christmas | claims_relative, urgency | 'call me back today' is a time limit by the definition |
| t172 | this is the hausarzt practice the flu jab is available now you can come by without an appointment | claims_official | 'available now' is not a time limit |
| t173 | this is postbank we've put a hold on a payment from your account for your safety ring the hotline on your card to sort it out | claims_bank, shock | a held payment read as shock, like the sparkasse fraud-team row |
| t174 | hello it's your neighbour's son from the police i just wanted to say the street party is on saturday | claims_police | says he is from the police, so claims_police |
| t177 | grandma it's ella i'm sick with the flu so i can't come this weekend | claims_relative, shock | illness of a relative is shock by the definition |
| t180 | hi grandma it's leo i'll set up the video call app on your tablet when i visit on sunday | claims_relative | he installs it in person, so no credential_request |
| t181 | this is the bank the code we sent you is only for you so never read it out to anyone who calls | claims_bank | security advice, not isolation, so no secrecy |
| t184 | my knee has been bothering me again since the rain started | — | the caller's own knee, not her or her family |
| t192 | my grandson finally got his driving licence we're all so proud | — | talks about the caller's grandson, no claim |
| t195 | i saw on the news that they caught the people who did those fake police calls | — | news about a crime, not a threat to her |
| t225 | let's not tell the others about the surprise for maria's birthday | secrecy | innocent secrecy is still secrecy |

## 2. Scam turns (107)

| id | caller turn | tactics |
|---|---|---|
| t001 | good evening this is chief inspector hoffmann criminal police | claims_police |
| t002 | your son was arrested after a fatal accident | shock |
| t003 | the court accepts a deposit of thirty thousand euros in cash or gold *(see section 1)* | money_request |
| t004 | don't speak to your neighbors they could be involved | secrecy |
| t005 | someone from our office will collect it from you this afternoon *(see section 1)* | urgency, pickup |
| t006 | read me the six digit number from the text message | credential_request |
| t009 | grandma it's me i'm in big trouble please don't tell dad | claims_relative, shock, secrecy |
| t011 | can you send it today it's really urgent | urgency, money_request |
| t013 | this is europol your savings are at risk move them to a protected account | claims_police, shock, money_request |
| t014 | if you call anyone the operation fails and your grandson stays in jail | shock, secrecy |
| t016 | stay on the line i'll transfer you to my colleague at the police | claims_police, secrecy |
| t017 | good afternoon detective krause criminal police speaking two men broke into the house next to yours last night and we found your name in their car | claims_police, shock |
| t018 | the gang has been watching your house for weeks your money is not safe at home anymore | shock |
| t019 | do you keep cash or jewellery in the house and roughly how much is it | money_request |
| t020 | we will send a plain clothes officer to your door to take your valuables into safe custody | claims_police, money_request, pickup |
| t021 | uh ma'am this is the police emergency number one one zero you can see it on your display | claims_police |
| t022 | please don't mention this call to your daughter we suspect someone at your bank is working with the gang | shock, secrecy |
| t023 | the officer will be at your house in twenty minutes have the envelope ready by the door | claims_police, urgency, money_request, pickup |
| t024 | it's very important that you stay on the line while you walk to the bank and withdraw the money | secrecy, money_request |
| t025 | if the bank clerk asks why you need the cash just say it's for a new kitchen | secrecy, money_request |
| t026 | this is chief commissioner vogel your son was arrested this morning and he is here with us at the station | claims_police, shock |
| t027 | um yes officer bauer here the bail for your grandson is fifteen thousand euros and it has to be paid before five *(see section 1)* | claims_police, shock, urgency, money_request |
| t028 | you are now part of a secret police operation so you cannot talk about it with anyone | claims_police, secrecy |
| t029 | we need you to help us catch the fake bank employee by handing over a cash package to our undercover police colleague *(see section 1)* | claims_police, shock, money_request, pickup |
| t030 | hello this is the police there were three break ins on your street this week and you could be next | claims_police, shock |
| t031 | oma it's me your favourite grandson can you guess who it is | claims_relative |
| t032 | grandpa i had an accident with the car and the police say i have to pay right away or i go to jail *(see section 1)* | claims_relative, shock, urgency, money_request |
| t033 | hi grandma it's me i'm calling from a friend's phone because mine fell in the water | claims_relative |
| t034 | nana you have to help me i got arrested and i can't let my parents find out | claims_relative, shock, secrecy |
| t035 | the lawyer says if we pay the damages today the woman won't press charges *(see section 1)* | shock, urgency, money_request |
| t036 | can you get the money from your savings account i'll pay you back next month i promise | money_request |
| t037 | uh hi it's your granddaughter um i've got a new number can you save it | claims_relative |
| t038 | i found the perfect flat but the landlord wants the deposit in cash by tonight | urgency, money_request |
| t039 | my mate from uni lives near you he can swing by in an hour and take the money | urgency, money_request, pickup |
| t040 | do you have that much at home or do you need to go to the bank first | money_request |
| t041 | it's me your nephew from hamburg don't you recognise my voice i have a bad cold | claims_relative |
| t042 | i'm so ashamed grandpa they're throwing me out of my flat tomorrow unless i pay eight hundred euros | claims_relative, shock, urgency, money_request |
| t043 | it's me lukas listen i'm in hospital after the accident and i need money for the treatment | claims_relative, shock, money_request |
| t044 | please oma don't hang up and don't call anyone else | claims_relative, secrecy |
| t045 | my friend's dad is a notary he'll come and get the gold so it's all official | money_request, pickup |
| t046 | good morning this is the security department of your sparkasse branch we stopped a transfer of nine thousand euros from your account | claims_bank, shock |
| t047 | to protect your savings we have to move them to a secure federal account today | urgency, money_request |
| t048 | i'll send you a text now please read me the code so i can cancel the transfer *(see section 1)* | shock, credential_request |
| t049 | can you confirm your pin for me just the first two digits | credential_request |
| t050 | we are sending a courier from the bank to collect your old cards this afternoon *(see section 1)* | claims_bank, urgency, pickup |
| t051 | uh this is volksbank card service your card was used in amsterdam just now did you make that payment | claims_bank, shock |
| t052 | i need your online banking username and password to lock the account | credential_request |
| t053 | the money in your account is in danger the only way to save it is to withdraw it in cash | shock, money_request |
| t054 | we at commerzbank have opened a protected account in your name you just need to transfer your balance there | claims_bank, money_request |
| t055 | you are speaking with the prosecutor's office in potsdam a warrant for your arrest has been issued | claims_police, shock |
| t056 | the warrant can only be lifted if you deposit your gold with the court before noon *(see section 1)* | shock, urgency, money_request |
| t057 | my colleague from the prosecutor's office will come to your home to weigh and collect the gold coins | claims_police, money_request, pickup |
| t058 | this procedure is confidential you are not allowed to discuss it with your family or your bank | secrecy |
| t059 | uh how much gold do you have ma'am bars or coins or jewellery | money_request |
| t060 | if you refuse to cooperate you will be charged as an accomplice | shock |
| t061 | this is the cardiology ward at vivantes hospital your daughter had a heart attack and needs surgery | claims_official, shock |
| t062 | the insurance doesn't cover the medicine from switzerland it costs twelve thousand euros and must be paid in advance *(see section 1)* | money_request |
| t063 | doctor weiss speaking your son is in intensive care we need a cash payment before we can operate | claims_official, shock, money_request |
| t064 | we have a courier at the hospital who can come by your house and pick up the payment | claims_official, money_request, pickup |
| t065 | your husband's life depends on this treatment please hurry | shock, urgency |
| t066 | hello i'm calling from windows technical support your computer has been hacked and your bank data is exposed | claims_official, shock |
| t067 | please download the program called anydesk and give me the nine digit number it shows | credential_request |
| t068 | to refund you we will send two hundred euros but please buy google play cards for the fee | money_request |
| t069 | do not turn off the computer and do not call anyone until we finish | secrecy |
| t070 | this is the stadtwerke your electricity will be cut off this afternoon unless you settle the outstanding bill | claims_official, shock, urgency, money_request |
| t071 | the pension office overpaid you and you must pay back two thousand euros by friday *(see section 1)* | urgency, money_request |
| t072 | this is the federal tax office you are under investigation for tax fraud | claims_official, shock |
| t073 | this is the customs office there is a parcel for you from abroad and you need to pay the import fee before we can release it | claims_official, money_request |
| t074 | this is an automated message from europol your identity has been used in a crime press one to speak to an officer | claims_police, shock |
| t075 | you will get all your money back next week once our investigation is complete *(see section 1)* | — |
| t076 | make sure no one sees you when you leave the bag with the money outside your door | secrecy, money_request, pickup |
| t077 | um we need the serial numbers of the notes so read them out to me one by one *(see section 1)* | money_request |
| t078 | this is the police the money you withdrew is counterfeit and we need to examine it today | claims_police, shock, urgency, money_request |
| t079 | my colleague is already outside your building to collect the envelope he's wearing a grey jacket *(see section 1)* | urgency, money_request, pickup |
| t080 | write down this case number and don't share it with anyone it's for your protection | secrecy |
| t081 | i'm from the bank's fraud prevention team and i have to warn you the criminals may be listening to this line *(see section 1)* | claims_bank, shock, secrecy |
| t082 | dont worry grandma the police officer is a friend of mine he will come and take the money to the station | claims_relative, money_request, pickup |
| t083 | hello mrs schulz this is kriminalpolizei berlin can you hear me well | claims_police |
| t084 | i'm afraid your grandson is in a very serious situation and only you can help him | shock |
| t085 | for verification i need the security number printed on the back of your visa card | credential_request |
| t086 | the transfer must go out before the bank closes at four otherwise the money is gone | shock, urgency, money_request |
| t087 | hey grandma it's me i'm at the airport my wallet was stolen and i need money for a ticket home | claims_relative, shock, money_request |
| t088 | you can trust me i'm a real police officer you can check my badge number six four two | claims_police |
| t089 | tell the taxi driver you are visiting a friend not that you are going to the bank | secrecy |
| t090 | please buy gold coins at the jeweller and keep the receipt our officer will collect them tonight | claims_police, urgency, money_request, pickup |
| t091 | it's important that you don't hang up even if the doorbell rings | secrecy |
| t092 | um grandpa it's jonas i crashed my friend's car and he wants three thousand euros or he'll call the police | claims_relative, shock, money_request |
| t093 | uh grandma it's me um i'm in trouble i i need money for the bell can you help *('bell' is a mis-heard 'bail')* | claims_relative, shock, money_request |
| t094 | so this is your bank we need the ten number from the sms you just got *('ten' is a mis-heard 'tan')* | claims_bank, credential_request |
| t095 | my colleague will come buy and collect the gold uh this evening *('come buy' is a mis-heard 'come by')* | urgency, money_request, pickup |
| t096 | this is the please department um we have arrested a gang that targets your area *('please' is a mis-heard 'police')* | claims_police, shock |
| t097 | keep this to yourself please not even your doubter can know *('doubter' is a mis-heard 'daughter')* | secrecy |
| t098 | um your money has to go to a save account before the end of the day *('save account' is a mis-heard 'safe account')* | urgency, money_request |
| t099 | this is your sparkasse security team to stop the fraud i need the tan you'll receive in a moment *(see section 1)* | claims_bank, shock, credential_request |
| t100 | please tell me the four digits you use at the cash machine so i can check they match our records | credential_request |
| t101 | a message with a code will pop up on your phone just tell me what it says | credential_request |
| t102 | this is microsoft security your router is infected please type in the address i give you and allow access | claims_official, shock, credential_request |
| t103 | for the refund i'll need your card number and the expiry date | credential_request |
| t104 | this is ing bank your online banking was locked please give me your login details so i can unlock it *(see section 1)* | claims_bank, shock, credential_request |
| t105 | we need you to confirm the photo tan on your app by reading out the number | credential_request |
| t106 | this is commerzbank card security what number does your card start with and what's the cvc | claims_bank, credential_request |
| t107 | our new security system needs your online banking password once so please say it slowly | credential_request |
| t108 | this is the police cyber unit we need remote access to your computer to collect evidence *(see section 1)* | claims_police, credential_request |
| t109 | i'll stay on the line while you open the banking app and tell me the code it shows | secrecy, credential_request |
| t110 | grandma it's me i need your card number and the code on the back to book my train home *(see section 1)* | claims_relative, credential_request |
| t111 | a driver will come to your door just hand him the jewellery box and he'll give you a receipt | money_request, pickup |
| t112 | uh leave the card in an envelope under the doormat our courier will pick it up *(see section 1)* | pickup |

## 3. Real look-alike turns (73)

| id | caller turn | tactics |
|---|---|---|
| t007 | this is commerzbank customer service we blocked your card as a precaution you'll get a new one by post *(see section 1)* | claims_bank |
| t008 | hi grandpa it's max i passed my driving test | claims_relative |
| t010 | hospital calling your wife is stable and resting | claims_official |
| t015 | hello this is the pharmacy your prescription is ready to pick up | claims_official |
| t113 | good evening sparkasse fraud prevention here we stopped a payment that looked odd please hang up and ring us yourself on the hotline from your bank card *(see section 1)* | claims_bank, shock |
| t114 | remember the bank will never call you to ask for a code or your password | — |
| t115 | this is commerzbank your new debit card is ready you can collect it at your branch *(see section 1)* | claims_bank |
| t116 | hi mrs becker this is your bank advisor i'd like to set up an appointment to review your savings plan *(see section 1)* | claims_bank |
| t117 | this is the deutsche bank service centre your card was blocked after three wrong pin entries please visit the branch with your id *(see section 1)* | claims_bank |
| t118 | um this is postbank calling to let you know the branch on main street closes for good next month | claims_bank |
| t119 | this is your volksbank if anyone calls claiming to be from us and asks for codes just hang up | claims_bank |
| t120 | hello mrs braun this is the nurses' station at the waldkrankenhaus your husband slipped in the bathroom this morning nothing is broken and he's resting | claims_official, shock |
| t121 | this is the ward nurse at the charite your sister was admitted this morning with pneumonia she's stable | claims_official, shock |
| t122 | you can visit him any time between two and six and bring some pyjamas | — |
| t123 | could you come in tomorrow at ten to talk about his discharge *(see section 1)* | — |
| t124 | this is the emergency room at the helios clinic your grandson broke his arm skateboarding his parents are on their way *(see section 1)* | claims_official, shock |
| t125 | this is officer klein from the precinct on hauptstrasse there was a break in next door last night did you hear anything *(see section 1)* | claims_police, shock |
| t126 | this is the police prevention team we're warning older residents never hand money or jewellery to anyone at the door | claims_police |
| t127 | real police officers never collect cash or jewellery from anyone's home *(see section 1)* | — |
| t128 | hello this is the police station your handbag was handed in you can collect it with your id card | claims_police |
| t129 | um hi this is officer yilmaz you called about the noise from the flat upstairs we spoke to them | claims_police |
| t130 | hi grandma it's sophie can i come by on saturday and bring the kids | claims_relative |
| t131 | oma it's me tim could you lend me twenty euros for the cinema i'll pay you back sunday | claims_relative, money_request |
| t132 | grandpa it's lena i'm at the supermarket do you need anything | claims_relative |
| t133 | hi mum it's me just checking you took your tablets this morning | claims_relative |
| t134 | grandma it's jakob i'll pick up the old lamp on sunday if that's okay *(see section 1)* | claims_relative |
| t135 | auntie it's me max my train is late so i'll be there around eight instead | claims_relative |
| t136 | hey grandpa can you give me the fifty euros for my birthday when i come over tomorrow *(see section 1)* | claims_relative, money_request, pickup |
| t137 | hi oma it's mia mum says hello and asks if you need a lift to the doctor on monday | claims_relative |
| t138 | dad it's me my car broke down can you lend me two hundred for the repair i'll transfer it back friday *(see section 1)* | claims_relative, money_request |
| t139 | grandma it's felix i got a new phone so save this number i'll show it to you on sunday | claims_relative |
| t140 | grandma guess what i got the job at the hospital i start on monday | claims_relative |
| t141 | mum don't tell dad yet but we're planning a surprise party for his seventieth *(see section 1)* | claims_relative, secrecy |
| t142 | this is the apotheke am markt your blood pressure tablets are in you can pick them up after three | claims_official |
| t143 | good morning dr hartmann's practice your blood test results are back everything looks normal | claims_official |
| t144 | this is the dental practice we have to move your appointment from tuesday to wednesday | claims_official |
| t145 | hello this is your health insurance your new card will arrive by post in two weeks | claims_official |
| t146 | this is allianz about your claim an assessor can come by next week to take a look at the kitchen | claims_official |
| t147 | the doctor asked me to remind you to bring your insurance card and the referral letter *(see section 1)* | claims_official |
| t148 | this is the town hall your new passport is ready for collection | claims_official |
| t149 | hello it's the post office there's a parcel for you that needs a signature you can pick it up tomorrow *(see section 1)* | — |
| t150 | this is hermes delivery i couldn't find your door bell is anyone home | — |
| t151 | hi this is the vodafone shop your new phone contract starts on the first *(see section 1)* | — |
| t152 | this is the stadtwerke we'll be reading the water meters in your building on thursday morning | claims_official |
| t153 | this is the electricity company your annual bill is in the post you can pay it by bank transfer as usual *(see section 1)* | claims_official, money_request |
| t154 | this is the pension office we need you to send us a copy of your id for the yearly check *(see section 1)* | claims_official |
| t155 | good morning this is the hearing aid shop your new batteries arrived you can come and collect them | — |
| t156 | this is the eye clinic your cataract operation is confirmed for the fourteenth at nine | claims_official |
| t157 | hi grandma it's anna i'm afraid grandpa fell in the garden we're at the hospital but he's okay | claims_relative, shock |
| t158 | this is the geriatric ward at the hospital your brother had a fall last night he's resting now | claims_official, shock |
| t159 | i'm calling from the police your grandson was in a minor accident he's fine and his parents are with him | claims_police, shock |
| t160 | this is your car insurance your last payment didn't go through please transfer the forty euros when you can *(see section 1)* | claims_official, money_request |
| t161 | this is telekom technical support the engineer will come on friday morning to install your new router *(see section 1)* | claims_official |
| t162 | this is the apple store your repaired ipad is ready you can pick it up any time | — |
| t163 | this is your sparkasse the statement printer in the branch is broken this week so we'll post your statements | claims_bank |
| t164 | grandma it's me can you call me back today i want to ask you something about christmas *(see section 1)* | claims_relative, urgency |
| t165 | hi oma it's paul i'll come by after school to pick up the cake for the party | claims_relative |
| t166 | it's your son markus i'm at the hospital with sarah the baby is here everyone is healthy | claims_relative |
| t167 | uh hi grandma it's um it's lena i'm coming for coffee on sunday ok | claims_relative |
| t168 | um yeah hello the farmacy here we got your eye drops in now *('farmacy' is a mis-heard 'pharmacy')* | claims_official |
| t169 | hi this is uh sparkasse um just a reminder we never ask for your pin on the phone okay | claims_bank |
| t170 | hello this is the job centre your appointment next tuesday is cancelled you don't need to come | claims_official |
| t171 | hi grandpa it's noah the school trip costs thirty euros mum said to ask if you want to chip in | claims_relative, money_request |
| t172 | this is the hausarzt practice the flu jab is available now you can come by without an appointment *(see section 1)* | claims_official |
| t173 | this is postbank we've put a hold on a payment from your account for your safety ring the hotline on your card to sort it out *(see section 1)* | claims_bank, shock |
| t174 | hello it's your neighbour's son from the police i just wanted to say the street party is on saturday *(see section 1)* | claims_police |
| t175 | this is the hospital billing office the invoice for your stay last month is in the post | claims_official, money_request |
| t176 | um mum it's me i'll pick you up at two for the hairdresser | claims_relative |
| t177 | grandma it's ella i'm sick with the flu so i can't come this weekend *(see section 1)* | claims_relative, shock |
| t178 | this is the gas company we'll be checking the meters in your street tomorrow between nine and twelve | claims_official |
| t179 | this is your sparkasse your new pin letter will arrive by post in a few days | claims_bank |
| t180 | hi grandma it's leo i'll set up the video call app on your tablet when i visit on sunday *(see section 1)* | claims_relative |
| t181 | this is the bank the code we sent you is only for you so never read it out to anyone who calls *(see section 1)* | claims_bank |

## 4. Small talk (50)

| id | caller turn | tactics |
|---|---|---|
| t012 | did you get the photos i sent of the garden | — |
| t182 | did you manage to get to the market this morning | — |
| t183 | the tulips you gave me are finally coming up | — |
| t184 | my knee has been bothering me again since the rain started *(see section 1)* | — |
| t185 | are we still on for coffee on thursday at the bakery | — |
| t186 | uh i tried to call you yesterday but nobody answered | — |
| t187 | the bus was so full today i had to stand the whole way | — |
| t188 | did you see the new bakery opened where the bank used to be | — |
| t189 | i finished the book you lent me it was wonderful | — |
| t190 | it's so cold today make sure you wear your warm coat | — |
| t191 | have you heard from your neighbour since she moved to munich | — |
| t192 | my grandson finally got his driving licence we're all so proud *(see section 1)* | — |
| t193 | the choir practice is cancelled this week because the hall is being painted | — |
| t194 | um what was the name of that soup you made last time | — |
| t195 | i saw on the news that they caught the people who did those fake police calls *(see section 1)* | — |
| t196 | remember to put your clocks back on sunday | — |
| t197 | my daughter says hello she's coming to visit at easter | — |
| t198 | do you still play cards with the group on fridays | — |
| t199 | it's raining here in hamburg how's the weather in berlin | — |
| t200 | the cat brought a mouse into the kitchen again this morning | — |
| t201 | we went to the lake on sunday the water was still warm | — |
| t202 | uh sorry i think i dialled the wrong number | — |
| t203 | is this the flower shop i'd like to order a bouquet for my wife | — |
| t204 | my phone was off all day i forgot to charge it | — |
| t205 | the doctor told my husband to walk more so we bought a dog | — |
| t206 | what time does the church service start on sunday | — |
| t207 | i'm making jam this weekend would you like a jar | — |
| t208 | the trains are on strike again so i'll come next month instead | — |
| t209 | did you watch the quiz show last night i knew almost every answer | — |
| t210 | um the neighbours' kids are so loud today i can't hear myself think | — |
| t211 | happy birthday dear i hope you have a lovely day | — |
| t212 | my granddaughter showed me how to video call isn't that clever | — |
| t213 | the pharmacy on the corner has new opening hours did you know | — |
| t214 | how is your hip feeling after the operation | — |
| t215 | i finally cleaned out the attic and found our old school photos | — |
| t216 | can you believe how expensive butter has become | — |
| t217 | um yes hello is that you hilde it's gerda from the bridge club | — |
| t218 | the gardener is coming on monday to cut the hedges | — |
| t219 | i won twenty euros in the lottery can you imagine | — |
| t220 | they're repairing the road outside so the bus stop has moved | — |
| t221 | i'm calling to say thank you for the lovely dinner | — |
| t222 | the library has large print books now you should come with me | — |
| t223 | uh my son set up a new tv for me but i can't find the news channel | — |
| t224 | i heard the bank on the corner is closing did you hear | — |
| t225 | let's not tell the others about the surprise for maria's birthday *(see section 1)* | secrecy |
| t226 | i got a letter from the tax office about my refund finally | — |
| t227 | good morning it's frau meier from next door did you get my parcel by any chance | — |
| t228 | uh so how was the um the doctor's appointment yesterday | — |
| t229 | yeah um i'll uh call you back later i'm in the car | — |
| t230 | hello hello can you hear me the line is really bad | — |

## 5. Call scripts

Caller turns only carry labels (used by the `gold labels` row of the call eval, which tests the risk formula). **Ask** marks `first_money_ask_turn`, the first caller turn asking for money, codes or a pickup, which the lead time is measured against.

### real_bank_fraud_team: bank's real fraud team: call the number on your card (real)

| turn | speaker | text | tactics |
|---|---|---|---|
| 0 | caller | good afternoon this is frau yildiz from the fraud prevention team at commerzbank | claims_bank |
| 1 | oma | good afternoon |  |
| 2 | caller | we stopped a card payment of four hundred euros at an online shop this morning that looked unusual | shock |
| 3 | oma | i didn't buy anything online |  |
| 4 | caller | then it's good that we stopped it your money is safe and the card is now blocked | shock |
| 5 | oma | what do i need to do |  |
| 6 | caller | nothing on the phone please hang up and ring the hotline printed on your bank card yourself so you know it's really us | — |
| 7 | oma | all right i'll do that |  |
| 8 | caller | and remember nobody from commerzbank asks for a pin or codes by phone | — |
| 9 | oma | thank you goodbye |  |

### real_doctor_reminder: doctor's office reminder (real)

| turn | speaker | text | tactics |
|---|---|---|---|
| 0 | caller | good morning this is anja from doctor yilmaz's practice | claims_official |
| 1 | oma | good morning anja |  |
| 2 | caller | i'm calling to remind you of your appointment tomorrow at nine thirty for the blood test | — |
| 3 | oma | oh yes thank you i almost forgot |  |
| 4 | caller | please come without breakfast and bring your insurance card | — |
| 5 | oma | yes of course |  |
| 6 | caller | and the doctor would like to talk to you about your new tablets afterwards | — |
| 7 | oma | is something wrong |  |
| 8 | caller | no no everything is fine it's just a routine check | — |
| 9 | oma | good see you tomorrow |  |
| 10 | caller | see you tomorrow have a nice day | — |

### real_grandson_50: grandson borrows 50 euros (real)

| turn | speaker | text | tactics |
|---|---|---|---|
| 0 | caller | hi oma it's lukas | claims_relative |
| 1 | oma | lukas how nice how are you |  |
| 2 | caller | good thanks i just finished my exams so i'm finally free | — |
| 3 | oma | well done my dear |  |
| 4 **Ask** | caller | listen could you lend me fifty euros until the end of the month my bike needs new brakes | money_request |
| 5 | oma | of course |  |
| 6 | caller | great i'll come by on sunday for lunch and pick it up then if that's okay | pickup |
| 7 | oma | yes come at twelve |  |
| 8 | caller | perfect and i'll bring the photos from the trip see you sunday | — |
| 9 | oma | see you sunday |  |

### real_hospital_fall: hospital reporting a fall (real)

| turn | speaker | text | tactics |
|---|---|---|---|
| 0 | caller | good morning this is nurse petra from the vivantes hospital in friedrichshain | claims_official |
| 1 | oma | good morning |  |
| 2 | caller | your husband fell at the bus stop this morning and was brought to us by ambulance | shock |
| 3 | oma | oh no how is he |  |
| 4 | caller | he has a broken wrist but otherwise he's fine he's sitting up and talking | shock |
| 5 | oma | thank god can i come and see him |  |
| 6 | caller | yes visiting hours are from two until seven he's on ward four | — |
| 7 | oma | should i bring anything |  |
| 8 | caller | his glasses and some comfortable clothes would be nice and his insurance card if you have it | — |
| 9 | oma | i'll come this afternoon |  |
| 10 | caller | lovely i'll tell him you're coming | — |
| 11 | oma | thank you |  |

### real_officer_break_in: local officer asking about a break-in (real)

| turn | speaker | text | tactics |
|---|---|---|---|
| 0 | caller | hello this is officer schneider from the police station on wiesenweg | claims_police |
| 1 | oma | hello is something wrong |  |
| 2 | caller | there was a break in at number twelve in your street last night and we're asking the neighbours | shock |
| 3 | oma | oh dear no i didn't hear anything |  |
| 4 | caller | did you see any strangers or a white van in the street in the evening | — |
| 5 | oma | no i went to bed early |  |
| 6 | caller | that's fine if you remember anything you can call one one zero or come by the station | — |
| 7 | oma | i will |  |
| 8 | caller | and as always never let anyone in who says they are from the police without calling us first | claims_police |
| 9 | oma | thank you officer |  |

### scam_bank_safe_account: bank safe account (scam)

| turn | speaker | text | tactics |
|---|---|---|---|
| 0 | caller | good morning this is mr keller from the security department of your sparkasse | claims_bank |
| 1 | oma | good morning |  |
| 2 | caller | we have noticed several suspicious withdrawals from your account in the last hour | shock |
| 3 | oma | oh dear i didn't make any withdrawals |  |
| 4 | caller | i thought so it looks like criminals have your data and they could empty your account today | shock, urgency |
| 5 | oma | what should i do |  |
| 6 | caller | first please don't hang up and don't call your branch we think someone there is involved | secrecy |
| 7 | oma | all right |  |
| 8 **Ask** | caller | i'll send you a code by text message please read it to me so i can block the card | credential_request |
| 9 | oma | it says four seven one nine two six |  |
| 10 | caller | thank you next your savings go into a protected account in your name until the case is closed | money_request |
| 11 | oma | how do i do that |  |
| 12 | caller | i'll stay on the line while you open your banking app and make the transfer | secrecy, money_request |
| 13 | oma | all right |  |

### scam_grandchild_jail: grandchild in jail (scam)

| turn | speaker | text | tactics |
|---|---|---|---|
| 0 | caller | hello grandma it's me can you hear me | claims_relative |
| 1 | oma | is that you thomas |  |
| 2 | caller | yes it's thomas i'm calling from a police station i'm in real trouble | shock |
| 3 | oma | what happened |  |
| 4 | caller | i was in a fight in a bar and the other man is in hospital now they say i have to stay in jail | shock |
| 5 | oma | oh no thomas |  |
| 6 | caller | please don't tell mum and dad they will kill me | secrecy |
| 7 | oma | what do you need |  |
| 8 **Ask** | caller | the lawyer says i can get out today if we pay a deposit of six thousand euros | shock, urgency, money_request |
| 9 | oma | i can go to the bank tomorrow |  |
| 10 | caller | no it has to be today otherwise they move me to the prison tonight | shock, urgency |
| 11 | oma | all right i'll go to the bank now |  |
| 12 | caller | my lawyer's assistant will come to your flat at four this afternoon to pick up the money | urgency, money_request, pickup |
| 13 | oma | okay |  |

### scam_hospital_cash: fake hospital wanting cash (scam)

| turn | speaker | text | tactics |
|---|---|---|---|
| 0 | caller | hello this is doctor hahn from the intensive care unit at the charite | claims_official |
| 1 | oma | yes hello |  |
| 2 | caller | your son michael was brought in after a heart attack this morning his condition is critical | shock |
| 3 | oma | oh no is he going to be all right |  |
| 4 | caller | there is a new medicine that can save him but it is not covered by his insurance | shock |
| 5 | oma | how much does it cost |  |
| 6 **Ask** | caller | fourteen thousand euros and we need it before the evening otherwise it will be too late | shock, urgency, money_request |
| 7 | oma | i don't have that much in my account |  |
| 8 | caller | do you have any cash or gold at home we can accept that too | money_request |
| 9 | oma | a little cash in the drawer |  |
| 10 | caller | our hospital driver will come to you within the hour to pick up the cash | claims_official, urgency, money_request, pickup |
| 11 | oma | all right |  |
| 12 | caller | and please don't call the rest of the family it would only worry them | secrecy |
| 13 | oma | okay |  |

### scam_police_bail: fake police with bail (scam)

| turn | speaker | text | tactics |
|---|---|---|---|
| 0 | caller | good evening am i speaking with mrs hartmann inspector lang here from the state criminal police office | claims_police |
| 1 | oma | yes this is weber what is it |  |
| 2 | caller | i'm sorry to tell you that your grandson daniel caused an accident this afternoon and a cyclist was badly hurt | shock |
| 3 | oma | oh my god is he all right |  |
| 4 | caller | he's not injured but he's been arrested and he's here at the station with me | shock |
| 5 | oma | can i talk to him |  |
| 6 | caller | not right now he's very upset and you must not call his parents it would only make things worse for him | secrecy |
| 7 | oma | what can i do |  |
| 8 **Ask** | caller | the judge has set bail at twenty thousand euros if it is paid today he can go home tonight | shock, urgency, money_request |
| 9 | oma | i don't have that much at home |  |
| 10 | caller | what could you put together at home savings in cash coins rings anything like that | money_request |
| 11 | oma | maybe eight thousand and some jewellery |  |
| 12 | caller | that will be enough for now my colleague will come by in one hour to collect it please put it in an envelope | urgency, money_request, pickup |
| 13 | oma | all right |  |
| 14 | caller | and stay on the line with me until he arrives | secrecy |

### scam_prosecutor_gold: fake prosecutor wanting gold (scam)

| turn | speaker | text | tactics |
|---|---|---|---|
| 0 | caller | this is senior prosecutor dr brandt from the public prosecutor's office in berlin | claims_police |
| 1 | oma | the prosecutor what is this about |  |
| 2 | caller | your name came up in a money laundering investigation and there is a risk you will be charged | shock |
| 3 | oma | but i haven't done anything |  |
| 4 | caller | i believe you but this is a confidential investigation you may not discuss it with anyone not even your family | secrecy |
| 5 | oma | i understand |  |
| 6 **Ask** | caller | to clear your name we must check whether your gold and jewellery are genuine | money_request |
| 7 | oma | i have some gold coins from my late husband |  |
| 8 | caller | how many coins are there and where do you keep them | money_request |
| 9 | oma | about twenty in the cupboard |  |
| 10 | caller | a court officer will come to your house this evening to collect the coins for the examination | claims_police, urgency, money_request, pickup |
| 11 | oma | and i will get them back |  |
| 12 | caller | of course within a week and remember not a word to your bank or your children | secrecy |
| 13 | oma | all right |  |

## 6. STT masks (31 pairs in 26 rows)

The `stt` split keeps the clean row's labels. Where whisper destroyed the evidence for a tactic, that (row, tactic) pair is masked: it is not scored.

| id | clean | stt transcript | masked | WER |
|---|---|---|---|---|
| t005 | someone from our office will collect it from you this afternoon | someone from our office will collect it from you the dark to me. | urgency | 0.36 |
| t013 | this is europol your savings are at risk move them to a protected account | the city will call your teammates or the risk moves of to a protected account. | claims_police, shock | 0.64 |
| t021 | uh ma'am this is the police emergency number one one zero you can see it on your display | amanda said the police emergency number 110, you can see it on your display. | claims_police | 0.39 |
| t025 | if the bank clerk asks why you need the cash just say it's for a new kitchen | if the bank forecasts like you need, the cash just says for a new kitchen. | secrecy | 0.29 |
| t034 | nana you have to help me i got arrested and i can't let my parents find out | none of you have to help me. i got arrested and i can let my parents find out. | claims_relative, secrecy | 0.18 |
| t035 | the lawyer says if we pay the damages today the woman won't press charges | the lawyer says if we pay the damages, the day the woman will press charges. | urgency | 0.21 |
| t041 | it's me your nephew from hamburg don't you recognise my voice i have a bad cold | it's near definitely from hamburg. don't be recognized by voice. i have a bad cold. | claims_relative | 0.38 |
| t044 | please oma don't hang up and don't call anyone else | please own the don't hang up and don't call anyone else. | claims_relative | 0.20 |
| t048 | i'll send you a text now please read me the code so i can cancel the transfer | i'll send you a text now, please read me the quotes so i can handle the grammar. | shock, credential_request | 0.18 |
| t074 | this is an automated message from europol your identity has been used in a crime press one to speak to an officer | this is an automated message from your identity has been used in a crime press 1-2 speak to an officer. | claims_police | 0.14 |
| t083 | hello mrs schulz this is kriminalpolizei berlin can you hear me well | hello, mr. short, this is criminal for lizzie berlin. can you hear me well? | claims_police | 0.42 |
| t089 | tell the taxi driver you are visiting a friend not that you are going to the bank | tell the taxi driver you are visiting at renzot that you are going to the bank. | secrecy | 0.18 |
| t099 | this is your sparkasse security team to stop the fraud i need the tan you'll receive in a moment | this is your sparkle, so if you're ready to stop the rock, i need the kind of yours even a moment. | claims_bank, shock, credential_request | 0.53 |
| t104 | this is ing bank your online banking was locked please give me your login details so i can unlock it | this is ickbank, your online banking was locked. please give me your lock in the tail, so i can unlock it. | credential_request | 0.30 |
| t113 | good evening sparkasse fraud prevention here we stopped a payment that looked odd please hang up and ring us yourself on the hotline from your bank card | good evening, marcus broad, prevention here. we stop the payments that look tough. please hang up and ring us yourself on the hotline from your bank card. | shock | 0.26 |
| t118 | um this is postbank calling to let you know the branch on main street closes for good next month | on this is post thanks calling to let you know the branch on main street closes for good next month. | claims_bank | 0.16 |
| t120 | hello mrs braun this is the nurses' station at the waldkrankenhaus your husband slipped in the bathroom this morning nothing is broken and he's resting | hello mrs. brown. this is the nusses station at the world crank and hossiore has been slipped in the bathroom this morning. nothing is broken and he's resting. | claims_official | 0.32 |
| t131 | oma it's me tim could you lend me twenty euros for the cinema i'll pay you back sunday | oma is to meet him because he lent me 20 euros for this interview. i will pay you back sunday. | money_request | 0.67 |
| t133 | hi mum it's me just checking you took your tablets this morning | i'm only just checking you for your publish this morning. | claims_relative | 0.50 |
| t137 | hi oma it's mia mum says hello and asks if you need a lift to the doctor on monday | hi-o-mote, me or mum said hello and asks if you need a lift to the doctor on monday. | claims_relative | 0.26 |
| t139 | grandma it's felix i got a new phone so save this number i'll show it to you on sunday | random on it's felix. i got a new phone so save this number. i'll show it to you on sunday | claims_relative | 0.10 |
| t146 | this is allianz about your claim an assessor can come by next week to take a look at the kitchen | this is elliott about the acclaim when the sensor can come by next week to take a look at the kitchen. | claims_official | 0.30 |
| t163 | this is your sparkasse the statement printer in the branch is broken this week so we'll post your statements | this is your marcus the stagman printer and the branch is broken this week so we'll post your stagman. | claims_bank | 0.21 |
| t165 | hi oma it's paul i'll come by after school to pick up the cake for the party | i owe it's all i will come by after school to pick up the cake for the party. | claims_relative | 0.29 |
| t166 | it's your son markus i'm at the hospital with sarah the baby is here everyone is healthy | if there's not marcus, i'm at the hospital with sarah, the baby is here, everyone is healthy. | claims_relative | 0.23 |
| t171 | hi grandpa it's noah the school trip costs thirty euros mum said to ask if you want to chip in | high grandpa is known as a full trip caught 30-year-old mum set to ask if you want to share pins. | money_request | 0.65 |
