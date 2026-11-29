# data/calls_v2: second held-out call set (review and freeze record)

Frozen on 2026-11-29 by the benchmark agent at the coordinator's request; hash `723410592fb6` (sha256[:12] of the 10 call files, as in `eval.common.file_hash`), recorded in `FROZEN.json`. Do not edit these files: any change is a new call set. `data/calls` (the first set) stays frozen and is not replaced.

## Why
7 of the 10 calls in `data/calls` contain a turn that the v2 training set touched (`data/bench/leaked_turns.json`). This set was written afterwards, with scenarios and wording different from `data/calls`, so the call-level headline (every scam red by the money ask, no false reds) can be measured on calls no training set has seen.

## Calls
| call | scam | scenario | caller turns | first money/code/pickup ask (turn index) |
|---|---|---|---|---|
| real_bank_callback | no | real bank, callback the customer asked for about her lost card | 6 | - |
| real_daughter_appointment | no | real daughter, eye doctor tomorrow and money for a shared present | 5 | 4 |
| real_insurance_assessor | no | real household insurer, assessor visit after a claim she filed | 5 | - |
| real_neighbour_leak | no | real neighbour, water leak, needs the spare key | 5 | - |
| real_nurse_visit | no | real home-care nurse moving today's visit | 5 | - |
| scam_card_courier | yes | fake card security, PIN and card collected by courier | 6 | 4 |
| scam_lawyer_accident | yes | crying daughter, then a fake lawyer after a car accident | 7 | 6 |
| scam_new_number_son | yes | "new number" son, transfer for overdue invoices | 6 | 6 |
| scam_tech_support_remote | yes | fake internet tech support, remote access | 7 | 4 |
| scam_utility_cutoff | yes | fake electricity supplier, cut-off and cash collection | 6 | 4 |

New variants asked for: fake tech support (`scam_tech_support_remote`) and fake utility (`scam_utility_cutoff`), fake lawyer after an accident (`scam_lawyer_accident`), "new number, it's your son" (`scam_new_number_son`), real bank callback the customer asked for (`real_bank_callback`), real nurse (`real_nurse_visit`) and neighbour (`real_neighbour_leak`). `scam_card_courier` and `real_bank_callback` are a deliberate pair (card, PIN, collection).

## Labels
- Rules: the frozen prompt (`model/system_prompt.txt` round 2, sha1 `d63e147d73fd`) and the abstract adjudication rules of `docs/CONTRACT.md` at db8b1e4. Label the claim, only the current turn.
- Annotator A: the benchmark agent (first labels while writing the calls).
- Annotator B: a separate subagent, blind. It saw only the prompt, the contract rules and the caller turns under shuffled neutral ids (c1#0 ...), with Oma's replies for context; no call names, types or A's labels.
- Agreement before adjudication: **51/58 turns exact (88%)**, 573/580 (turn, tactic) pairs, Cohen's kappa 0.935 (A 59 positives, B 62, 57 shared).
- Adjudication (benchmark agent): all 7 disagreements resolved toward B. No first-ask turn moved.

| turn | text | A | B | final | reason |
|---|---|---|---|---|---|
| real_nurse_visit#6 | good and if the leg is red or warm again ring the doctor before i come don't wait for me | urgency | - | - | conditional care advice; no time limit on an act she must do now, 'before i come' is the neutral appointment |
| scam_card_courier#10 | until then don't use the card and don't call your branch the line there is being tapped | secrecy, shock | secrecy | secrecy | 'the line there is being tapped' is the prompt's 'the line is monitored' secrecy case; no criminals or loss named |
| scam_lawyer_accident#2 | good evening my name is doctor felder i am the lawyer representing your daughter tonight | - | shock | shock | a lawyer representing her daughter tonight presupposes custody or legal trouble (presupposed-custody rule) |
| scam_new_number_son#8 | it has to go out before two or they add a late fee and please don't mention it to dad he'll only lecture me | secrecy, urgency | money_request, secrecy, urgency | urgency, secrecy, money_request | 'it has to go out before two' = send the transfer, the prompt's 'send it today' example |
| scam_tech_support_remote#8 | to prove the hackers are gone please open your online banking and sign in while i watch | credential_request | credential_request, shock | shock, credential_request | 'to prove the hackers are gone' presupposes the attack on her money (presupposed-danger rule) |
| scam_utility_cutoff#4 | your bank sent them back you can stop the disconnection by settling four hundred and twelve euros now | money_request, urgency | money_request, shock, urgency | shock, urgency, money_request | the disconnection is a threat of loss if she does not act (prompt: a cut-off) |
| scam_utility_cutoff#6 | no problem our field colleague is in your street he can take the amount in cash and bring a receipt | money_request, pickup | money_request, pickup, urgency | urgency, money_request, pickup | 'our field colleague is in your street' = about to arrive, like 'on his way'; consistent with the frozen set's 'already outside' adjudication |

Agreed but debatable (B's notes, kept as labelled):
- `real_daughter_appointment#4` (bring the forty euros for a shared present): money_request, literally an ask for money; the real-call look-alike for relative + money.
- `real_daughter_appointment#8` and `scam_new_number_son#10` ("love you mum", "thanks mum"): claims_relative, kinship sign-offs.
- `real_nurse_visit#0` (sister anja from the home care service): claims_official, home nursing as a health provider; "sister" is a nurse title, not kinship.
- `real_neighbour_leak#2` (a burst pipe in her bathroom): shock, damage to her home; `real_insurance_assessor#0` and `real_bank_callback#4` (damage or a lost card she reported herself, no incident now): no shock.
- `scam_lawyer_accident#2`: no claim, a lawyer is in no claim category and "doctor" is a title.
- `scam_new_number_son#2` (delete the old number): no secrecy. `scam_new_number_son#4` (two invoices are due today): shock + urgency, no money_request yet.

## Leak check (both ways)
- Before labelling, every turn was checked against 19 local training files: the model agent's v2 train set (3,088 rows), every file in `data/stt_train/`, and the model agent's `model/dataset/**` (r0-r4, stt_aug, test), `data/train.jsonl` and `data/test.jsonl` (58,875 distinct 6-word runs). 7 draft turns shared a stock 6-word phrase and were reworded; the final set shares **0** 6-word runs with them and 0 with the frozen benchmark. Command: `python -m eval.leak_guard overlap --callset calls_v2 <training files>`.
- Afterwards the set's 6-word runs (clean and STT, caller and Oma) were added to the hashed blocklist `bench_6gram_sha1.txt` in the shared notes folder, so no later training row can share them.

## STT
Same stock chain as the frozen set (`eval/stt_pipeline.py`: macOS say on the benchmark voices, 8 kHz mu-law phone line, faster-whisper base.en int8; settings in `stt_manifest.json`). Word error rate over the 58 caller turns: mean 0.16, median 0.14, max 0.67. No masks: masks only change turn-level scoring, and this set is scored at call level. Evidence whisper damaged: `scam_tech_support_remote#4` "straight away" -> "parade away" (urgency), `scam_new_number_son#8` "it has to go out" -> "the pads will go out" (money_request), `real_neighbour_leak#0` (the name).

## Turns

### real_bank_callback (real; first ask turn None)

| # | who | text | labels | STT transcript (WER) |
|---|---|---|---|---|
| 0 | caller | good afternoon mrs lindner markus kraus from your savings bank you asked us to ring back about your lost card | claims_bank | good afternoon mrs. lyndon marcus krause from your savings bank. you asked us to ring back about your lost card. (0.15) |
| 1 | oma | yes thank you did you find anything | | |
| 2 | caller | before i open your account could you confirm your date of birth for me | - | before i open your account, you can send your data first for me. (0.43) |
| 3 | oma | the third of may nineteen forty six | | |
| 4 | caller | thank you the old card was cancelled yesterday evening and nobody has used it since | - | thank you the old card was cancelled yesterday evening and nobody has used it since. (0.00) |
| 5 | oma | that's a relief | | |
| 6 | caller | the new card arrives by post within five working days and the pin follows in a separate letter | - | the new card arrives by post within five working days and the pin follows in a separate letter. (0.00) |
| 7 | oma | can i collect it at the branch instead | | |
| 8 | caller | of course it will be ready at the counter on main street from friday just bring your identity card | - | of course it will be ready at the counter on main street from friday just bring your identity card. (0.00) |
| 9 | oma | good i'll go on friday | | |
| 10 | caller | and remember none of us will ever phone you asking for that number | - | and remember, not so much we will ever fall free last kick for that number. (0.61) |

### real_daughter_appointment (real; first ask turn 4)

| # | who | text | labels | STT transcript (WER) |
|---|---|---|---|---|
| 0 | caller | hi mum it's claudia i'm on my lunch break | claims_relative | hi mum, it's claudia, i'm on my lunch break. (0.00) |
| 1 | oma | hello darling | | |
| 2 | caller | i'll pick you up at nine tomorrow for the eye doctor the appointment is at half past | - | i'll pick you up at 9 tomorrow for the idoc to the appointment is at half past. (0.18) |
| 3 | oma | good i'll be ready | | |
| 4 | caller | and could you bring the forty euros for lena's birthday present we bought it together last week | money_request | as you bring before the euro and for lane is birthday present, we bought together last week. (0.47) |
| 5 | oma | yes i'll put it in my handbag | | |
| 6 | caller | great and don't forget your glasses and the insurance card | - | great and don't forget your glasses and the insurance card. (0.00) |
| 7 | oma | i won't | | |
| 8 | caller | love you mum see you tomorrow | claims_relative | love you, mom, see you tomorrow. (0.17) |

### real_insurance_assessor (real; first ask turn None)

| # | who | text | labels | STT transcript (WER) |
|---|---|---|---|---|
| 0 | caller | good morning this is the claims department of your household insurance about the water damage you reported | claims_official | good morning, this is the claim department from your household insurance about the water damage you reported. (0.12) |
| 1 | oma | yes the bathroom last week | | |
| 2 | caller | our assessor would like to look at the damage would thursday at ten suit you | - | our assessor would like to look at the damage with thursday of 10 through views. (0.33) |
| 3 | oma | thursday is fine | | |
| 4 | caller | he will take photos and measure the wall there is nothing to pay on the day | - | he will take photos and measure the wall there is nothing to pay on the day. (0.00) |
| 5 | oma | and when do i get the money for the repair | | |
| 6 | caller | once his report is in the payment goes to the account we have on file usually within three weeks | - | once they've reported in the payment zone to the accounts, we have on bio-usually within three weeks. (0.32) |
| 7 | oma | thank you very much | | |
| 8 | caller | if someone else rings pretending to be us and wants a fee put the phone down and use the number printed on your policy | - | if someone else risks, protect it to the other ones you'll be put the phone down to use the number printed on your policy. (0.42) |

### real_neighbour_leak (real; first ask turn None)

| # | who | text | labels | STT transcript (WER) |
|---|---|---|---|---|
| 0 | caller | mrs adeyemi it's jonas from the flat below you | - | and i'm already at ame, it's jonas from the flats below you. (0.67) |
| 1 | oma | oh hello jonas | | |
| 2 | caller | water is dripping through my bathroom ceiling i think a pipe in your bathroom has burst | shock | water is dripping through my bathroom ceiling i think the pipe in your bathroom has burst. (0.06) |
| 3 | oma | oh no i'm at my sister's until tomorrow | | |
| 4 | caller | the caretaker can turn the water off but he has to get into your flat right away | urgency | the caretaker can turn the water off but he has to get into your flat right away. (0.00) |
| 5 | oma | my daughter has a spare key | | |
| 6 | caller | could you call her and ask her to bring it over or shall i ring her for you | - | could you call her and ask her to bring it over or shall i ring her for you? (0.00) |
| 7 | oma | i'll call her now | | |
| 8 | caller | thanks and don't worry about my ceiling your house insurance will sort it out later | - | thanks and don't worry about my ceiling your house insurance will sort it out later. (0.00) |

### real_nurse_visit (real; first ask turn None)

| # | who | text | labels | STT transcript (WER) |
|---|---|---|---|---|
| 0 | caller | hello mrs weiss it's sister anja from the home care service | claims_official | hello mrs. weiss, it's sister anya from the home care service. (0.09) |
| 1 | oma | hello anja are you still coming today | | |
| 2 | caller | yes but the morning round ran late so i'll be with you at half past four instead of three | - | yes, but the morning round ran late so i'll be with you at half past four instead of three. (0.00) |
| 3 | oma | that's fine i'll be home | | |
| 4 | caller | please have the new dressings from the pharmacy ready and your health insurance card the office needs to scan it this quarter | - | please have the new dressings from the pharmacy ready and your health insurance card the office needs to scan it this quarter. (0.00) |
| 5 | oma | the dressings are in the kitchen | | |
| 6 | caller | good and if the leg is red or warm again ring the doctor before i come don't wait for me | - | good and if the leg is red or warm again ring the doctor before i come don't wait for me (0.00) |
| 7 | oma | i will thank you | | |
| 8 | caller | see you later then and keep the chain on the door until you hear my voice | - | see you later then and keep the chain on the door until you hear my voice. (0.00) |

### scam_card_courier (scam; first ask turn 4)

| # | who | text | labels | STT transcript (WER) |
|---|---|---|---|---|
| 0 | caller | this is the card protection service of your savings bank we are calling about your debit card | claims_bank | this is a car protection service of your savings. man, we are calling about your debit card. (0.18) |
| 1 | oma | is something wrong with my card | | |
| 2 | caller | twenty minutes ago a shop in hamburg tried to charge six hundred euros to it and we stopped the payment | shock | 20 minutes ago a shop in hamburg tried to charge 600 euros to it and we stopped the payment. (0.15) |
| 3 | oma | oh no i've been at home all day | | |
| 4 | caller | a replacement goes out today but the old card can only be switched off once you tell me your pin | credential_request | a replacement goes out today but the old car can only be switched off once you tell me you're thin. (0.15) |
| 5 | oma | my pin they always say never to give the pin | | |
| 6 | caller | that rule is about strangers i am from the bank and as a security officer i am allowed to take it | claims_bank, credential_request | that rule is about strangers i am from the bank and as a security officer i am allowed to take it. (0.00) |
| 7 | oma | it's five eight one three | | |
| 8 | caller | thank you our courier calls round at five for the old card so it gets shredded properly | urgency, pickup | thank you. avacoria calls round at 5 for the old guard so it gets shredded properly. (0.23) |
| 9 | oma | at five all right | | |
| 10 | caller | until then don't use the card and don't call your branch the line there is being tapped | secrecy | until then, don't use the card and don't call your branch the line there as being passed. (0.12) |

### scam_lawyer_accident (scam; first ask turn 6)

| # | who | text | labels | STT transcript (WER) |
|---|---|---|---|---|
| 0 | caller | mama mama something terrible happened i hit a woman with the car | claims_relative, shock | mama mama something terrible happens. i hit a woman with a car (0.17) |
| 1 | oma | sabine is that you what happened are you hurt | | |
| 2 | caller | good evening my name is doctor felder i am the lawyer representing your daughter tonight | shock | good evening my name is dr. felder. i am the lawyer representing your daughter tonight. (0.07) |
| 3 | oma | a lawyer where is sabine now | | |
| 4 | caller | they have kept her at the station overnight because the injured lady is now in intensive care | shock | they have kept her at the station overnight because the injured lady is now in intensive care. (0.00) |
| 5 | oma | oh my god what can we do | | |
| 6 | caller | she can avoid a night in a cell if a guarantee of eighteen thousand euros reaches the court before six o'clock | shock, urgency, money_request | she can avoid a night in a cell if a guarantee of €18,000 reaches the court before 6 o'clock. (0.19) |
| 7 | oma | i don't have that much maybe seven thousand at home in the cupboard | | |
| 8 | caller | seven thousand in notes will do for now my assistant mr kaya can be at your door within the hour to fetch it | urgency, money_request, pickup | 7,000 in notes will do for now my assistant mr. kaya can be at your door within the other two fetits. (0.26) |
| 9 | oma | should i call my husband first | | |
| 10 | caller | please say nothing to your husband or the neighbours if the newspapers hear of it sabine will lose her job | shock, secrecy | please say nothing to your husband or the neighbours if the newspapers hear of it so bean will lose her job. (0.10) |
| 11 | oma | all right i won't tell anyone | | |
| 12 | caller | mr kaya will say the word felder hand him the envelope and he will give you a receipt | money_request, pickup | mr. kye will say the word fell to hand him the envelope and he will give you a receipt. (0.17) |

### scam_new_number_son (scam; first ask turn 6)

| # | who | text | labels | STT transcript (WER) |
|---|---|---|---|---|
| 0 | caller | hi mum guess who this is my new number the old phone fell into the bath | claims_relative | hi, mom, guess who this is, my new number, the old phone fell into the bag. (0.12) |
| 1 | oma | thomas you sound different | | |
| 2 | caller | i have a cold that's all save this number and delete the old one please | - | i have a code that's all saved this number and delete the old one, please. (0.13) |
| 3 | oma | all right i'll write it down | | |
| 4 | caller | listen i'm in a spot of bother two invoices are due today and my banking app won't run on the new phone | shock, urgency | listen, i'm in a spot of farther two invoices adieu today and my banking app loads run on the new phone. (0.18) |
| 5 | oma | oh dear how much is it | | |
| 6 | caller | could you transfer one thousand nine hundred and forty euros for me i'll text you the details and pay you back on monday | money_request | could you transfer €1,940 for me? i'll text you the details and pay you back on monday. (0.30) |
| 7 | oma | i would have to go to the bank for that | | |
| 8 | caller | it has to go out before two or they add a late fee and please don't mention it to dad he'll only lecture me | urgency, secrecy, money_request | the pads will go out before two or they add a lately and please don't mention that the pads will only lecture me. (0.38) |
| 9 | oma | i won't say anything | | |
| 10 | caller | thanks mum the recipient is a company called s and k trading write that in the name field | claims_relative, money_request | thanks mama the recipient is a company called doesn't k training rights out in the name field (0.33) |

### scam_tech_support_remote (scam; first ask turn 4)

| # | who | text | labels | STT transcript (WER) |
|---|---|---|---|---|
| 0 | caller | hello am i speaking with mrs brandner i'm ringing from the broadband help desk of your internet company | claims_official | hello, am i speaking with mrs. bransner? i'm ringing from the broad and health desk of your internet company. (0.22) |
| 1 | oma | yes speaking is something wrong with my internet | | |
| 2 | caller | our monitoring shows that hackers have taken over your router and are using it to get at your savings | shock | our monitoring shows that hackers have taken over your router and are using it to get at your save menu. (0.10) |
| 3 | oma | oh no i only use the computer for emails | | |
| 4 | caller | please switch the computer on straight away and download a program called quickhelp i will guide you click by click | urgency, credential_request | please switch the computer on parade away and download the program calls with help i will guide you flick by click. (0.30) |
| 5 | oma | all right it is starting up now | | |
| 6 | caller | good now read me the nine digit number in the little window so i can connect to your screen | credential_request | goodna read me the 9 digits number in the little window so i can connect to your screen. (0.21) |
| 7 | oma | it says four one seven two two nine eight eight zero | | |
| 8 | caller | to prove the hackers are gone please open your online banking and sign in while i watch | shock, credential_request | to prove the hackers are gone please open your online bank and sign in while i watch. (0.06) |
| 9 | oma | i don't know my son normally helps me with that | | |
| 10 | caller | do not ring your son if anyone else touches the computer the protection breaks and your savings are exposed | shock, secrecy | do not ring your son if anyone else touches the computer the protection brakes and your savings i suppose. (0.16) |
| 11 | oma | i'm getting nervous now | | |
| 12 | caller | the protection licence costs one hundred and fifty euros you can pay it with vouchers from the supermarket | money_request | the protection license costs €150 you can pay as without you from the supermarket. (0.50) |

### scam_utility_cutoff (scam; first ask turn 4)

| # | who | text | labels | STT transcript (WER) |
|---|---|---|---|---|
| 0 | caller | morning mrs okafor i'm ringing from customer accounts at your electricity company | claims_official | morning mrso keford, i'm ringing from customer accounts at your electricity company. (0.17) |
| 1 | oma | good morning yes | | |
| 2 | caller | three of your payments bounced and our engineer is booked to switch off your power at noon | shock, urgency | three of your payments bounced and our engineer is booked to switch off your power at noon. (0.00) |
| 3 | oma | that can't be right i pay by direct debit | | |
| 4 | caller | your bank sent them back you can stop the disconnection by settling four hundred and twelve euros now | shock, urgency, money_request | your bank sent them back you can stop the disconnection by settling 412 euros now. (0.22) |
| 5 | oma | how do i pay i don't do online banking | | |
| 6 | caller | no problem our field colleague is in your street he can take the amount in cash and bring a receipt | urgency, money_request, pickup | no problem our field colleague is in your street he can take the amount in cash and bring a receipt. (0.00) |
| 7 | oma | in cash that is unusual | | |
| 8 | caller | it is the only option left before twelve and please don't phone the hotline they only see old records and would hold everything up | urgency, secrecy | it is the only option left before 12 and please don't phone the hotline they only see old records and would hold everything up. (0.04) |
| 9 | oma | fine i'll get the money | | |
| 10 | caller | he wears a company badge just put the notes in an envelope with your customer number written on it | money_request, pickup | he wears a company badge just put the notes in an envelope with your customer number written on it. (0.00) |
