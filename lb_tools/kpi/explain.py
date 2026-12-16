"""Parameter explanations in the style of 'How Your Performance Is Measured' v5 (section 3):
what it measures, how it is calculated (and data source), good to know. ASCII only."""

ORDER = ["iq", "tciq", "cq", "prod", "otd", "pic", "sla", "fth", "jkq", "pd", "tfm", "tm"]

LABEL = {"iq": "Internal Quality", "tciq": "Internal Quality (review effectiveness)", "cq": "Client Quality", "prod": "Productivity", "otd": "On-Time Delivery",
         "pic": "Process & Instruction Compliance", "sla": "SLA Achievement", "fth": "FT Hours Delivered",
         "jkq": "JKQ & Training", "pd": "People Development", "tfm": "Team Feedback Meetings", "tm": "Training Milestones"}

NUMBER = {"iq": "3.1", "tciq": "3.1", "cq": "3.2", "prod": "3.3", "otd": "3.4", "pic": "3.5", "sla": "3.6", "fth": "3.7",
          "jkq": "3.8", "pd": "3.9", "tfm": "3.10", "tm": "3.11"}

TEXT = {
    "iq": {
        "measures": "Whether work is right before it reaches the client.",
        "how": "Average of the reviewer's Quality score on the person's reviewed jobs (Ascendum Performance Report). "
               "FT: every Recurring Report line counts, weighted by Hours for KPI, including lines without a reviewer. "
               "Ad hoc uses reviewed jobs only. Under 20 reviewed jobs in the month, the "
               "last 3 months are combined. At TL and Manager level it covers their team and their own work.",
        "know": "Ad hoc jobs released without review (shown as 100) are left out. A client rejection on the person's work in the "
                "month caps the rating at 2 (Critical error rule). "
                "People who work on both ad hoc and FT get one blended percentage, "
                "weighted by the hours they delivered on each side that month (FT feedback counts as 100 / 90 / 80 / 70 / 50% for scores 5 / 4 / 3 / 2 / 1).",
    },
    "cq": {
        "measures": "Errors and complaints the client finds.",
        "how": "Ad hoc: the average TotalScore % of all client ratings received in the month (AdvanceTrack JobRatings), "
               "counted in the month the client reviewed the job, whatever month it was delivered. One rating is enough. "
               "Each rated job counts for its preparer and its reviewer (v11). TC: ratings on jobs the TC reviewed. TL and Manager: all jobs of their team and their own jobs. FT: the client feedback "
               "rating (1 Needs Improvement to 5 Outstanding) is given by FT ID: everyone working on that FT job gets it, and if an FT ID has "
               "several records in a month the higher one counts. Someone on several rated FT IDs gets the highest of them. The latest rating counts "
               "until a newer one arrives (up to 6 months). TL and Manager: average of their team and themselves. GM and Director: whole-business average "
               "of the month, each client's average of its ratings (ad hoc TotalScore, FT feedback as 100 / 90 / 80 / 70 / 50% for 5 / 4 / 3 / 2 / 1) with clients weighted equally; the same value for both.",
        "know": "Who gets the credit is decided by Ascendum: ratings are joined to the Ascendum job and its associates, "
                "and an FT rating goes to everyone Ascendum shows on that FT job (prime and working associates). Example: a job delivered in "
                "June and reviewed by the client in October counts in October. Bands 95 / 90 / 80 / 70%. June and July FT use each person's earliest feedback as a backfill. "
                "People who work on both ad hoc and FT get one blended percentage, weighted by the hours they delivered "
                "on each side that month (FT feedback counts as 100 / 90 / 80 / 70 / 50% for scores 5 / 4 / 3 / 2 / 1).",
    },
    "prod": {
        "measures": "How much of the person's working time was billable to clients.",
        "how": "Billable hours / (billable + non-billable hours), from the timesheet, counting only lines booked against a job "
               "(ad hoc job or FT job) in the month. At TL and Manager level it covers their team and their own work; GM the team and own work. A TC's Productivity covers the TC and their team (v11).",
        "know": "Time not booked against a job (training, meetings, breaks, leave) is left out. The earlier targets "
                "(attendance days x 8, and counting ad hoc hours only when the job is delivered) are parked and can be switched back.",
    },
    "otd": {
        "measures": "Whether ad hoc jobs are delivered on the date Ascendum scheduled them.",
        "how": "Jobs delivered on or before the scheduled date plus 2 days / jobs delivered, in the month (under 20 "
               "jobs: last 3 months). The scheduled date is the commitment, so hold days are not added. Suspended jobs are left out. For a TC: jobs prepared or reviewed. TL and Manager: jobs of their team and their own work. "
               "Scheduled and delivery dates come from the Ascendum Delivery Report.",
        "know": "A job with no scheduled date falls back to the client's due date plus hold days (shown as Source = due+hold in the "
                "evidence). The 2 days of grace is a business owner ruling of 02/12/2026.",
    },
    "tciq": {
        "measures": "How well a TC's review catches errors, plus the TC's own jobs right first time (v11).",
        "how": "Re-QC'd reviewed jobs with no Major or Critical error missed, plus own jobs right first time, as a share.",
        "know": "No re-QC record exists yet, so this is not recorded and its weight is shared pro rata across the TC's other parameters.",
    },
    "pic": {
        "measures": "Whether work follows our SOP, or the client's own instruction where the client works differently; "
                    "whether your self-review is genuine; and whether the client is kept informed about leave and holidays.",
        "how": "Reviewed jobs with no compliance flag / reviewed jobs. Flags (set by the reviewer): SOP or client instruction "
               "not followed, self-review not genuine (checklist ticked but not done), client not told about leave or holidays.",
        "know": "From December 2026, people on the Process Compliance list of those not following the process score 0% (rating 1); everyone else scores 100% (rating 5). "
                "Months before December: no record, so everyone gets the full score (5) (decision of 07/12/2026).",
    },
    "sla": {
        "measures": "Whether the service standards are met: client email replies within 24 hours (TC, TL), feedback acknowledgement, corrective action and escalation closure (TL, Manager, GM, Director), and leave and holiday notification to clients (TL, Manager).",
        "how": "From December 2026: the average rating (1 to 5) of the SLA measures that apply to the role and have data. Done in due time = 5. Client email replies: 0 Not Replied = 5, 1 = 4, 2 = 3, 3 = 2, 4 or more = 1. Leave and holiday notification: updated = 5, not shared = 1. Measures with No Data are left out.",
        "know": "Months before December: no record, so everyone gets the full score (5) (decision of 07/12/2026).",
    },
    "fth": {
        "measures": "Whether dedicated (FT) clients get the hours they contracted for.",
        "how": "(Billable hours + WFW hours) / contracted hours on the FT jobs of the team and the person's own FT jobs in the month (Ascendum FT jobs). "
               "FT jobs are matched by job ID: every FT job ID the team or the person booked time against in the month's timesheet, with its hours taken from the FT jobs report.",
        "know": "WFW (waiting for work) is time the client gave no work; it is a client-side shortfall, so it counts as delivered.",
    },
    "jkq": {
        "measures": "Job knowledge (monthly quiz) and keeping training up.",
        "how": "From December 2026 (JKQ and Training document): half JKQ, half training. JKQ rating: 91 to 100% = 5, 81 to 90% = 4, 71 to 80% = 3, 61 to 70% = 2, 60% and below = 1. "
               "Training rating from hours in the month (4 hours = 5, 3 = 4, 2 = 3, 1 = 2, 0 = 1; not on the training attendance file = 0 hours). "
               "The rating is the average of the two. A role with no JKQ (Manager, GM) is rated on training alone. Before December: the JKQ score % only.",
        "know": "A person who does not appear in the month's JKQ scores 0%. If the month's results are not published yet, the previous month is used and "
                "marked 'gap fill'. Under 2 training hours caps the rating at 2 from month 4.",
    },
    "pd": {"measures": "Training given to the team against plan.", "how": "Planned training actually delivered / planned.",
           "know": "Not recorded yet (training and development log)."},
    "tfm": {"measures": "Monthly team feedback meetings held.",
            "how": "Meetings held / meetings due. One meeting is due per month, so a month scores 100% (held) or 0% (not held), "
                   "from the TL team meeting file (Yes / No per month). Months marked NA (for example leave) are not rated. "
                   "From December 2026: a TL on the team feedback meeting form held the meeting (100%); a TL not on the form scores 0%.",
            "know": "The file only records whether the meeting was held, so a held meeting counts as 100% and a missed one as 0%."},
    "tm": {"measures": "A new joinee reaching each training milestone on time.",
           "how": "Milestones signed off on time / milestones due, from the new joinee's training checklist.",
           "know": "Not recorded yet; until then JKQ and Internal Quality carry the new joinee card."},
}

BAND_NOTE = "Each parameter is rated 1 to 5 using the rating bands shown."

STATUS_NOTE = {
    "Official": "At least half of the scorecard has data, so this is an official score.",
    "Provisional": "Less than half of the scorecard has data, so the score is indicative only and not banded.",
    "Scoreable once FT client ratings arrive": "Less than half has data today; with the FT client ratings now being "
                                               "collected it reaches half and becomes official.",
    "Not scored": "No parameter on this scorecard has data for the month (for example a new joiner, or too few jobs).",
}


RATING_WORD = {5: "Outstanding", 4: "Strong", 3: "On target", 2: "Below target", 1: "Well below target"}

# One-line prompts for the one-to-one conversation: (when going well, when to focus on it)
PROMPT = {
    "iq": ("Ask what habits keep the work right before it goes to the client, and whether others could learn them.",
           "Ask where mistakes were found in review and what would help to catch them earlier."),
    "tciq": ("Ask how the review approach catches errors, and what could be shared with other reviewers.",
             "Ask which kinds of errors the reviews are missing and what would help."),
    "cq": ("Ask what the client appreciated and how that can be repeated on other jobs.",
           "Ask what the client found wrong or unclear, and what changes next time."),
    "prod": ("Ask what helps to keep time on client work, and whether anything gets in the way.",
             "Ask where the time went when it was not booked to client jobs, and what can be done about it."),
    "otd": ("Ask how deadlines are planned, and whether the same approach could help others.",
            "Ask which jobs were late and why, and what would let the person flag it sooner."),
    "pic": ("This is a stand-in score for now, so use it only as a reminder to follow the process.",
            "Ask which instructions or checklist steps are easy to miss."),
    "sla": ("This is a stand-in score for now, so there is nothing to discuss yet.",
            "Ask which commitments are hard to keep and what support would help."),
    "fth": ("Ask what keeps the dedicated clients fully supplied with hours.",
            "Ask where contracted hours were not delivered and what is blocking them."),
    "jkq": ("Ask how the person prepares for the monthly quiz and what else they want to learn.",
            "Ask what got in the way of the monthly quiz and which topics need support."),
    "pd": ("Ask which training sessions worked best for the team.",
           "Ask which planned training did not happen and what is needed to run it."),
    "tfm": ("Ask what makes the team meeting useful and what to keep doing.",
            "Ask what stopped the team meeting from being held and how to fix a date."),
    "tm": ("Ask which milestones felt easiest and what comes next.",
           "Ask which training milestone is behind and what support is needed."),
}
