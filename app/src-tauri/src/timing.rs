//! Puts a downloaded subtitle in time with the video: the same steps as scripts/timing.py, which explains them and is used
//! where this program is not there. In Python a film costs seconds of work. Change both together; tests/test_timing.py compares them.
const REACH: i64 = 600;
pub type Line = (f64, f64);
fn round(x: f64) -> i64 { x.round_ties_even() as i64 }
fn tick(x: f64) -> i64 { round(x / 0.1) }
fn moments(b: &[u8]) -> Vec<f64> {
    let d = |i: usize, n: usize| i + n <= b.len() && b[i..i + n].iter().all(u8::is_ascii_digit);
    let num = |i: usize, j: usize| b[i..j].iter().fold(0u64, |n, c| n * 10 + (c - b'0') as u64) as f64;
    let (mut out, mut i) = (vec![], 0);
    while i < b.len() {
        let mut j = i;
        while j < b.len() && b[j].is_ascii_digit() { j += 1 }
        if j == i { i += 1 }
        else if j + 10 <= b.len() && b[j] == b':' && d(j + 1, 2) && b[j + 3] == b':' && d(j + 4, 2) && matches!(b[j + 6], b',' | b'.') && d(j + 7, 3) {
            out.push(num(i, j) * 3600. + num(j + 1, j + 3) * 60. + num(j + 4, j + 6) + num(j + 7, j + 10) / 1000.);
            i = j + 10
        } else { i = j }
    }
    out
}
fn spans(t: &str) -> Vec<Line> {
    t.split('\n').filter(|l| l.contains("-->")).map(|l| moments(l.as_bytes())).filter(|m| m.len() == 2).map(|m| (m[0], m[1])).collect()
}
fn near(times: impl Iterator<Item = f64>, size: i64) -> Vec<f64> {
    let mut out = vec![0f64; size as usize];
    for t in times {
        let at = tick(t);
        for d in -4..5i64 {
            if at + d >= 0 && at + d < size {
                let c = [1., 1., 0.7, 0.4, 0.2][d.unsigned_abs() as usize];
                let o = &mut out[(at + d) as usize];
                *o = o.max(c)
            }
        }
    }
    out
}
fn first_best(v: &[f64]) -> usize { let mut at = 0; for i in 1..v.len() { if v[i] > v[at] { at = i } } at }
fn follow(lines: &[Line], track: &[Line], part: f64) -> (f64, Vec<i64>) {
    let (pad, width) = (REACH + 10, (2 * REACH + 1) as usize);
    let size = tick(lines.iter().fold(track[track.len() - 1].1, |m, l| m.max(l.1))) + 2 * REACH + 20;
    let begin = near(track.iter().map(|l| l.0 + pad as f64 * 0.1), size);
    let end = near(track.iter().map(|l| l.1 + pad as f64 * 0.1), size);
    let (mut best, mut jumps, mut jumped) = (vec![0f64; width], vec![], vec![false; width * lines.len()]);
    for (n, l) in lines.iter().enumerate() {
        let (i, j) = ((tick(l.0) + pad - REACH) as usize, (tick(l.1) + pad - REACH) as usize);
        if part < 1. && begin[i..i + width].iter().chain(&end[j..j + width]).all(|x| *x == 0.) { jumps.push(0); continue }
        let top = first_best(&best);
        let least = if part == 1. { best[top] - 10. } else { -1. };
        jumps.push(top);
        for (o, x) in jumped[n * width..(n + 1) * width].iter_mut().zip(&best) { *o = *x < least }
        for ((x, s), e) in best.iter_mut().zip(&begin[i..i + width]).zip(&end[j..j + width]) { *x = x.max(least) + (s + e) / 2. }
    }
    let mut at = first_best(&best);
    let top = best[at];
    let mut shifts = vec![0; lines.len()];
    for n in (0..lines.len()).rev() {
        shifts[n] = at as i64 - REACH;
        if jumped[n * width + at] { at = jumps[n] }
    }
    let chance = (begin.iter().sum::<f64>() + end.iter().sum::<f64>()) / 2. / (size - 2 * pad) as f64 / part;
    ((top / lines.len() as f64 / part - chance) / (1. - chance).max(0.01), shifts)
}
fn split(track: &[Line]) -> Vec<&[Line]> { track.chunk_by(|a, b| b.0 - a.0 <= 120.).collect() }
fn moved(lines: &[Line], shift: i64) -> impl Iterator<Item = Line> + '_ { lines.iter().map(move |l| (l.0 + shift as f64 * 0.1, l.1 + shift as f64 * 0.1)) }
fn share(lines: &[Line], track: &[Line], shift: i64) -> (f64, usize) {
    let size = round((lines.iter().fold(0f64, |m, l| m.max(l.1)) + 60.).max(track[track.len() - 1].1) / 0.1) + 50;
    let (begin, end, parts) = (near(track.iter().map(|l| l.0), size), near(track.iter().map(|l| l.1), size), split(track));
    let long: f64 = parts.iter().map(|p| p[p.len() - 1].0 + 3. - p[0].0).sum();
    let chance = (begin.iter().sum::<f64>() + end.iter().sum::<f64>()) / 2. / (long / 0.1);
    let there: Vec<Line> = moved(lines, shift).filter(|l| parts.iter().any(|p| p[0].0 - 0.5 <= l.0 && l.0 <= p[p.len() - 1].0 + 3.)).collect();
    let got = there.iter().map(|l| begin[tick(l.0).max(0) as usize] + end[tick(l.1).max(0) as usize]).sum::<f64>() / 2.;
    ((got / there.len().max(1) as f64 - chance) / (1. - chance).max(0.01), there.len())
}
fn steady(lines: &[Line], track: &[Line], shift: i64) -> bool {
    let mut compared = 0;
    for piece in split(track) {
        let (first, last) = (piece[0].0, piece[piece.len() - 1].1);
        let there: Vec<f64> = moved(lines, shift).map(|l| l.0).filter(|a| first - 10. < *a && *a < last + 10.).collect();
        if piece.len() < 6 || there.len() < 6 { continue }
        let begin = near(piece.iter().map(|l| l.0 - first + 30.), round((last - first + 60.) / 0.1));
        let (mut top, mut here) = (0f64, 0f64);
        for d in -100..101i64 {
            let got: f64 = there.iter().map(|a| tick(a - first + 30.) + d).filter(|a| *a >= 0 && (*a as usize) < begin.len()).map(|a| begin[a as usize]).sum();
            top = top.max(got);
            if (-4..5).contains(&d) { here = here.max(got) }
        }
        if top > 1.5 * here + 1. { return false }
        compared += 1
    }
    compared >= 3
}
fn in_a_pause(lines: &[Line], shifts: &mut [i64]) {
    let gap = |m: usize| lines[m].0 - lines[m - 1].0;
    let mut n = 1;
    while n < shifts.len() {
        let back = (shifts[n - 1] - shifts[n]) as f64 * 0.1;
        if back > 0. && (0. ..=back).contains(&gap(n)) {
            if let Some(m) = (n.saturating_sub(15).max(1)..(n + 15).min(shifts.len())).filter(|m| gap(*m) > back).min_by_key(|m| m.abs_diff(n)) {
                let new = if m < n { shifts[n] } else { shifts[n - 1] };
                shifts[m.min(n)..m.max(n)].fill(new);
                n = n.max(m)
            }
        }
        n += 1
    }
}
fn clock(x: f64) -> String { let x = round(x * 1000.); format!("{:02}:{:02}:{:02},{:03}", x / 3600000, x / 60000 % 60, x / 1000 % 60, x % 1000) }
/// The text with its lines in time and what was done, or None when it fits to none of the tracks
pub fn in_time(text: &str, tracks: &[Vec<Line>], part: f64) -> Option<(String, String)> {
    let lines = spans(text);
    if lines.len() < 5 { return None }
    let (mut fit, mut shifts, mut track) = (-1000., vec![], None);
    for t in tracks.iter().filter(|t| t.len() as f64 >= 20. * part && t.len() < 4 * lines.len()).take(12) {
        let p = follow(&lines, t, part);
        if p.0 > fit { (fit, shifts) = p; track = Some(t) }
    }
    let (track, mut speed, least) = (track?, 1f64, if part == 1. { 0.2 } else { 0.38 });
    let faster = |s: f64| lines.iter().map(|l| (l.0 * s, l.1 * s)).collect::<Vec<_>>();
    if fit < least || part < 1. {
        for s in [24. / 23.976, 23.976 / 24., 25. / 23.976, 23.976 / 25., 25. / 24., 24. / 25.] {
            let p = follow(&faster(s), track, part);
            if p.0 > fit { (fit, shifts) = p; speed = s }
        }
    }
    if fit < least { return None }
    let quick = faster(speed);
    if part < 1. {
        let (fit, there) = share(&quick, track, shifts[0]);
        if fit < 0.34 || there < 20 || !steady(&quick, track, shifts[0]) { return None }
    } else if fit < 0.5 {
        let away = |d: f64| follow(&quick.iter().map(|l| (l.0 + d, l.1 + d)).collect::<Vec<_>>(), track, 1.).0;
        if fit - away(130.).max(away(260.)) < 0.08 { return None }
    }
    in_a_pause(&quick, &mut shifts);
    if speed == 1. && shifts.iter().all(|s| s.abs() < 2) { return Some((text.into(), "was in time".into())) }
    let mut new: Vec<Line> = lines.iter().zip(&shifts).map(|(l, s)| ((l.0 * speed + *s as f64 * 0.1).max(0.), (l.1 * speed + *s as f64 * 0.1).max(0.))).collect();
    for n in 1..new.len() { if shifts[n - 1] != shifts[n] && new[n - 1].1 > new[n].0 && new[n].0 > new[n - 1].0 { new[n - 1].1 = new[n].0 } }
    let mut new = new.into_iter();
    let out: Vec<String> = text.split('\n').map(|l| if l.contains("-->") && moments(l.as_bytes()).len() == 2 { let (a, b) = new.next().unwrap(); clock(a) + " --> " + &clock(b) } else { l.into() }).collect();
    let mut said: Vec<String> = vec![];
    for n in 0..shifts.len() { if n == 0 || shifts[n] != shifts[n - 1] { said.push(format!("{}{}.{} s", if shifts[n] < 0 { '-' } else { '+' }, shifts[n].abs() / 10, shifts[n].abs() % 10)) } }
    Some((out.join("\n"), said.join(", then ") + &if speed != 1. { format!(", speed {speed:.3}") } else { String::new() }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};
    use std::{io::Write, process::{Command, Stdio}};

    /// Lines with pauses that are never the same
    fn speech(mut seed: u64, seconds: f64) -> Vec<Line> {
        let mut next = |from: f64, to: f64| { seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407); from + (seed >> 40) as f64 / (1u64 << 24) as f64 * (to - from) };
        let (mut at, mut out) = (5., vec![]);
        while at < seconds { let long = next(0.8, 4.); out.push((at, at + long)); at += long + if next(0., 1.) < 0.5 { 0.2 } else { next(0.5, 9.) } }
        out
    }
    fn srt(lines: impl Iterator<Item = Line>) -> String { lines.map(|l| format!("1\n{} --> {}\nOlá", clock(l.0), clock(l.1))).collect::<Vec<_>>().join("\n\n") }

    #[test]
    fn the_same_as_in_python() {
        let (short, long) = (speech(1, 1300.), speech(2, 6000.));
        let pieces: Vec<Line> = long.iter().copied().filter(|l| (l.0 - 600.) % 1200. >= 0. && (l.0 - 600.) % 1200. < 60. && l.0 >= 600.).collect();
        let cases = [
            (srt(short.iter().map(|l| if l.0 < 700. { (l.0 + 1.5, l.1 + 1.5) } else { (l.0 + 3., l.1 + 3.) })), short.clone(), 1.),
            (srt(short.iter().copied()), short.clone(), 1.),
            (srt(speech(3, 1300.).into_iter()), short, 1.),
            (srt(long.iter().map(|l| ((l.0 + 20.) / 1.001, (l.1 + 20.) / 1.001))), pieces.clone(), 0.05),
            (srt(speech(4, 6000.).into_iter()), pieces, 0.05),
        ];
        let here: Vec<Value> = cases.iter().map(|(t, track, part)| json!(in_time(t, &[track.clone()], *part))).collect();
        let done = |v: &Value| v[1].as_str().map(String::from);
        assert_eq!(here.iter().map(done).collect::<Vec<_>>(), [Some("-1.5 s, then -3.0 s".into()), Some("was in time".into()), None, Some("-20.1 s, speed 1.001".into()), None]);
        let mut python = Command::new("python3").args(["-c", "import sys, json; sys.path.insert(0, '../../scripts'); import timing; print(json.dumps([timing.steps(t, [k], p) for t, k, p in json.load(sys.stdin)]))"])
            .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
        python.stdin.take().unwrap().write_all(json!(cases).to_string().as_bytes()).unwrap();
        assert!(serde_json::from_slice::<Vec<Value>>(&python.wait_with_output().unwrap().stdout).unwrap() == here, "Python says something else");
    }
}
