# Test footage

Put real walkaround videos here (mp4, webm or mov), 30 to 60 seconds each, daylight, phone held sideways.
Write the day's 3 digit code on paper and show it against a wall in each real video.

Add one line per video to labels.csv:

    file,true_stage,is_fake,required_stage,code
    h01_front.mp4,S3,no,S3,417
    laptop_fake.mp4,S6,yes,S6,

true_stage is what the house really is (S0 to S6). is_fake is yes for a phone filming a screen or photo.
required_stage is the stage the test instalment asks for. code is the number shown on paper, blank if none.
