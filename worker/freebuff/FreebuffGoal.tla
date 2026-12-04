------------------------- MODULE FreebuffGoal -------------------------
VARIABLE state

Init == state = "StartingApp"
Terminal == {"GoalComplete", "DailyUsageExhausted"}

Decision == CASE state = "StartingApp" -> "wait for app"
              [] state = "WaitingForFirstMessage" -> "wait for input"
              [] state = "EnteringGoal" -> "send goal"
              [] state = "WorkingOnGoal" -> "wait for reply"
              [] state = "ChatIdle" -> "continue goal"
              [] state = "HourBoundary" -> "continue same chat"
              [] state \in Terminal -> "stop"

Next == CASE Decision = "wait for app" -> state' = "WaitingForFirstMessage"
          [] Decision = "wait for input" -> state' = "EnteringGoal"
          [] Decision \in {"send goal", "continue goal", "continue same chat"} ->
               state' \in {"WorkingOnGoal", "HourBoundary", "DailyUsageExhausted"}
          [] Decision = "wait for reply" ->
               state' \in {"ChatIdle", "HourBoundary", "GoalComplete"}
          [] Decision = "stop" -> UNCHANGED state

Spec == Init /\ [][Next]_state /\ WF_state(Next)
OneGoal == [](state = "WorkingOnGoal" => [](Decision # "send goal"))
StopStaysStopped == [](state \in Terminal => [] (state \in Terminal))
StartupProgress == (state = "StartingApp") ~> (state = "EnteringGoal")
=======================================================================
