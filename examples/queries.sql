-- Last five/ten COMPLETED DAILY games; full windows only. No invented missed-day scores.
SELECT game_date,score,
 CASE WHEN count(*) OVER w5=5 THEN avg(score) OVER w5 END AS last_five,
 CASE WHEN count(*) OVER w10=10 THEN avg(score) OVER w10 END AS last_ten
FROM current_self_results WHERE kind='daily'
WINDOW w5 AS (ORDER BY game_date ROWS 4 PRECEDING),
       w10 AS (ORDER BY game_date ROWS 9 PRECEDING)
ORDER BY game_date;

-- Latest daily friends standings and when they were actually observed.
SELECT b.game_date,b.fetched_at,e.username,e.rank,e.score,e.answers_state
FROM latest_friend_boards b JOIN friend_entries e USING(observation_id)
ORDER BY b.game_date DESC,e.rank;

-- Your score vs a friend's on each round of a given date. Parameters: date, username.
SELECT mine.round_number,mine.display_answer AS your_answer,mine.score AS your_score,
       theirs.display_answer AS friend_answer,theirs.score AS friend_score
FROM current_self_rounds mine
JOIN latest_friend_boards b ON b.game_date=mine.game_date
JOIN friend_entries e ON e.observation_id=b.observation_id
JOIN round_results theirs ON theirs.result_id=e.result_id AND theirs.round_number=mine.round_number
WHERE mine.kind='daily' AND mine.game_date=? AND e.username=?
ORDER BY mine.round_number;

-- Observed Krillion answers, including version/provenance rather than pretending
-- every answer set is complete or final.
SELECT g.kind,g.scope,g.source_game_key,a.round_number,x.canonical_answer,x.score,
       a.completeness,o.fetched_at
FROM answer_sets a JOIN accepted_answers x USING(answer_set_id)
JOIN games g USING(game_id) JOIN observations o USING(observation_id)
WHERE x.is_krillion=1 ORDER BY o.fetched_at DESC;
