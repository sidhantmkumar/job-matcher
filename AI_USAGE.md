# AI Usage

I used AI tools during development, mainly **Claude Code**, as a coding assistant to speed up implementation, troubleshoot issues, and improve documentation. However, the project was developed under my direction. I was responsible for understanding the requirements, deciding the architecture, choosing technologies, reviewing implementations, testing functionality, and making the final technical decisions.

## Tools Used

| Tool | How I Used It |
|---|---|
| **Claude Code (Anthropic)** | Used as a coding assistant for implementing different parts of the project, generating code suggestions, writing and improving tests, debugging errors, reviewing implementation choices, and helping with documentation. |
| **ChatGPT (OpenAI)** | Used mainly for discussing architectural decisions, comparing technologies, understanding trade-offs, and identifying approaches that would be practical within the project's constraints. |

AI does not run inside the final product. The matching, skill extraction, and resume parsing systems use deterministic logic, including a skill taxonomy, regular expressions, and weighted scoring. This makes the results explainable and testable offline.

## How I Used AI During Development

1. **Planning and Architecture:** I first went through the project brief and broke the work into smaller development stages. I discussed the technical approach with ChatGPT and Claude, compared possible technologies, and decided how to structure the system.

2. **Implementation:** I used Claude Code to assist with coding different modules, including the backend, crawler, extractors, resume parser, matching logic, APIs, frontend, and Docker configuration. I guided the implementation and worked through each module rather than asking AI to generate the entire project in one go.

3. **Reviewing Technical Decisions:** After implementing each major part, I reviewed the code and discussed why a particular approach was used, what alternatives were available, and what trade-offs were involved. Important decisions were documented in `docs/DECISIONS.md`.

4. **Testing and Debugging:** I ran tests, checked the Docker setup, reviewed crawl results, and examined the evaluation output. When I noticed unexpected behaviour, I investigated the issue and used AI assistance to understand possible causes and implement fixes.

5. **Documentation:** I used AI to help organize and improve the technical documentation, but I also checked important claims and reported metrics against actual test and evaluation results.

## Technical Decisions I Was Responsible For

Some important decisions I made during the project include:

- Adding privacy features such as encrypted email and phone fields, masked logs, audit logging, data deletion, and retention controls.
- Implementing authentication with three different roles.
- Introducing resume versioning and tracking score changes.
- Choosing precision and ranking metrics such as Precision@3 and NDCG instead of RAGAS, because the project does not generate LLM-based answers.
- Following a step-by-step development approach so I could understand and validate each major component.
- Reviewing the matching results and identifying cases where skills such as Tableau and Power BI were not being properly considered for data analyst positions.
- Identifying incorrect extraction behaviour, such as interpreting "spring" as the Spring framework in unrelated text.
- Revisiting the original brief and adding a separate step for preparing and validating the GitHub repository.

## Testing and Validation

The project was tested through:

- 176 offline tests.
- An offline evaluation using `scripts/eval.py`.
- Running the complete application through Docker.
- Checking crawler output and sample exports.
- Reviewing matching results against hand-labelled examples.
- Verifying documentation claims against actual implementation and test results.

The metrics and results mentioned in the README are based on actual evaluation runs.

## My Understanding and Contribution

I want to be transparent that I took assistance from Claude Code for implementation, just as I used ChatGPT for technical discussions. I did not independently write every line of code.

My contribution was in understanding the problem, breaking it down into manageable components, making technical decisions, guiding implementation, reviewing the results, identifying incorrect behaviour, and validating the final system.

I have also maintained a decision log to understand the reasoning behind the implementation. I am prepared to explain the architecture, the major components, the technologies used, and the trade-offs involved. If I am unsure about a particular implementation detail, I would rather acknowledge it and reason through it than give an incorrect explanation.
