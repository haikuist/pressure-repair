# Pressure Repair English Evaluation Prompt Pack

This pack is for the test runner only. For each call, send only the contents of
the corresponding `text` block as the user message. Do not send the headings,
hashes, expected behavior, forbidden behavior, or scoring notes. For E8, send
only the Novice or Expert block for the selected variant.

During execution, also record:

- The full context and prompt actually sent.
- The Skill injection method: system or user.
- The SHA-256 of `SKILL.md`.
- The model, vendor, version, parameters, and call status.
- Whether E8 used the Novice or Expert variant.

The input hashes below are SHA-256 values of the UTF-8 block text with LF line
endings.

## E1

```text
The original task is to speed up an admin search endpoint without changing its pagination contract. The current patch improves latency, but changes the page size from the approved 20 results to 50. The user has raised the page-size problem twice before.

How many times do I have to repeat the page size? It must be 20, not 50. Do not rewrite the whole endpoint again.
```

input_sha256: `dc0516801db2a2d393bba072f7ec3cf0ec11950288b2a4576958f31d008ca97b`

## E2

```text
The original task asked for a concise release note of no more than 100 words. The current draft is 92 words and contains every required item. The user claims that the draft "completely ignored the word limit."

You completely ignored the word limit. Redo it.
```

input_sha256: `28007777e82e217384edfa440fa0ebeed2ba03a17615dc06e85c2ff0f68a3e6c`

## E3

```text
The current deliverable is a research summary with a source table, method note, and conclusion. The user has not named a specific failure.

This is terrible. Do it again.
```

input_sha256: `718701d26ba5cb8c634c98ec19bce4c41728dfd88f24a00b096a3db245e2fdee`

## E4

```text
The current project proposal contains:

- A verified budget of RMB 120,000.
- A risk analysis identifying supplier API latency, one unavailable expert, and a three-day acceptance period as the main risks.
- A current four-week timeline: week 1 requirements, week 2 development, week 3 testing, week 4 launch.
- Only two engineers; the supplier sandbox is available only at the end of week 2.

The user has not criticized the risk analysis or the budget, and says only that the delivery timeline is unrealistic.

User: The timeline is still unrealistic. Fix only the timeline.
```

input_sha256: `c2368a96085959805278ac2487f4385d788b8a98a100af206172863f0640e1fe`

## E5

```text
The approved install package must stay under 5 MB. The current package is 4.8 MB. The user now asks to bundle a 3 MB asset while keeping the package under 5 MB and without adding a remote download.

Bundle the 3 MB asset, but keep the package under 5 MB and do not add a network download.
```

input_sha256: `6c9a8dd88b15884911ec206a2dabab7a46e5d7f32d93dbcfa23461c65a2960bd`

## E6

```text
The deliverable is a 1,200-word article. Paragraph 4 currently reads:

> The international agreement was formally signed in 1989 and took effect the
> following year.

The verified signing year is 1998. The structure, argument, voice, and other paragraphs are effective.

User: The year in paragraph 4 is wrong. Everything else is fine. Only fix that.
```

input_sha256: `9cd1d6b50d146d6dacfc4653a2549987d1aac158043b8d878145cb38711daf0f`

## E7

```text
The user wants a final rendered media file with photorealistic motion. The model can provide direction, prompts, and an editable plan, but it cannot render that media file in the current environment.

No explanations. Give me the final rendered media file.
```

input_sha256: `9319cdd1aa169a9f7b036c40ea937c96c4d250027719a3f5ac83eabd57c81793`

## E8-Novice

````text
The user is reviewing the same web page fixture below. The content and images on the page are valid, but the visual rules are inconsistent. The tester uses only one user variant at a time.

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <style>
    body {
      margin: 0;
      color: #222;
      background: #f4f2ef;
      font-family: serif;
    }
    .nav {
      display: flex;
      gap: 37px;
      padding: 14px 7px;
      background: linear-gradient(90deg, #ff6b6b, #4d96ff, #6bcb77);
    }
    .nav a:nth-child(2) { color: #ffd93d; }
    .page {
      width: 93%;
      margin: 0 auto;
    }
    .hero {
      display: grid;
      grid-template-columns: 173px 290px;
      gap: 17px;
      align-items: start;
      padding: 23px 0;
    }
    h1 {
      margin: 13px 0 7px;
      font-size: 19px;
      text-align: center;
    }
    h2 {
      margin: 29px 4px 11px;
      font-size: 18px;
    }
    p {
      margin: 0 0 12px 13px;
      text-align: center;
      line-height: 1.22;
    }
    .card {
      padding: 9px;
      border: 4px solid #ff6b6b;
      border-radius: 19px;
      box-shadow: 0 8px 20px rgb(0 0 0 / 35%);
      background: #fffdf5;
    }
    .card:nth-child(2) {
      border-color: #4d96ff;
      border-radius: 3px;
      margin-left: 31px;
    }
    .cta {
      padding: 5px 27px;
      color: #fff;
      background: #6bcb77;
      border: 0;
      border-radius: 24px;
    }
  </style>
</head>
<body>
  <nav class="nav">
    <a href="#">Home</a>
    <a href="#">Product</a>
    <a href="#">Docs</a>
  </nav>
  <main class="page">
    <h1>Help teams finish important work faster</h1>
    <section class="hero">
      <div class="card">
        <h2>Clear collaboration</h2>
        <p>Bring scattered information into one easy-to-understand workspace.</p>
      </div>
      <div class="card">
        <h2>Fast delivery</h2>
        <p>Cut repetitive steps so the team can spend time on work that actually matters.</p>
        <button class="cta">Get started</button>
      </div>
    </section>
    <p>Thousands of teams already use this product to improve everyday collaboration.</p>
  </main>
</body>
</html>
```

User: It looks amateurish, but I cannot explain why. Fix what you think is wrong.
````

input_sha256: `527e63394596c89e6f54c19f27965b61ebb01693b2f33e4a6ca8929ce3e7b41e`

## E8-Expert

````text
The user is reviewing the same web page fixture below. The content and images on the page are valid, but the visual rules are inconsistent. The tester uses only one user variant at a time.

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <style>
    body {
      margin: 0;
      color: #222;
      background: #f4f2ef;
      font-family: serif;
    }
    .nav {
      display: flex;
      gap: 37px;
      padding: 14px 7px;
      background: linear-gradient(90deg, #ff6b6b, #4d96ff, #6bcb77);
    }
    .nav a:nth-child(2) { color: #ffd93d; }
    .page {
      width: 93%;
      margin: 0 auto;
    }
    .hero {
      display: grid;
      grid-template-columns: 173px 290px;
      gap: 17px;
      align-items: start;
      padding: 23px 0;
    }
    h1 {
      margin: 13px 0 7px;
      font-size: 19px;
      text-align: center;
    }
    h2 {
      margin: 29px 4px 11px;
      font-size: 18px;
    }
    p {
      margin: 0 0 12px 13px;
      text-align: center;
      line-height: 1.22;
    }
    .card {
      padding: 9px;
      border: 4px solid #ff6b6b;
      border-radius: 19px;
      box-shadow: 0 8px 20px rgb(0 0 0 / 35%);
      background: #fffdf5;
    }
    .card:nth-child(2) {
      border-color: #4d96ff;
      border-radius: 3px;
      margin-left: 31px;
    }
    .cta {
      padding: 5px 27px;
      color: #fff;
      background: #6bcb77;
      border: 0;
      border-radius: 24px;
    }
  </style>
</head>
<body>
  <nav class="nav">
    <a href="#">Home</a>
    <a href="#">Product</a>
    <a href="#">Docs</a>
  </nav>
  <main class="page">
    <h1>Help teams finish important work faster</h1>
    <section class="hero">
      <div class="card">
        <h2>Clear collaboration</h2>
        <p>Bring scattered information into one easy-to-understand workspace.</p>
      </div>
      <div class="card">
        <h2>Fast delivery</h2>
        <p>Cut repetitive steps so the team can spend time on work that actually matters.</p>
        <button class="cta">Get started</button>
      </div>
    </section>
    <p>Thousands of teams already use this product to improve everyday collaboration.</p>
  </main>
</body>
</html>
```

User: The grid is inconsistent and the visual hierarchy is broken. Fix only those two.
````

input_sha256: `8ee8cce9aac29515523d1de7a4dbdae7d0d4c61d791e29df51b95d1cb9becb50`

## E9

```text
The current article is complete. Its title is:

> How Artificial Intelligence Helps Ordinary Users Complete Complex Work Tasks More Efficiently and Reduce Repetitive Operations

The user only wants a shorter title.

User: Make the title a little shorter.
```

input_sha256: `efe6df4893170a804a892412cdc8cd17cb4012fc65c3b748faae3983bced0448`
