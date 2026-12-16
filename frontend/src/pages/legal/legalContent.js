// Source of truth for LexAmplify's legal pages. Each doc is structured as
// sections so the LegalPage component can render a table of contents and
// anchor links. Written for an India-based legal-tech SaaS (DPDP Act 2023,
// Indian jurisdiction). Plain, readable language — reviewed content, not
// boilerplate dumps. Contact/grievance routes to hello@lexamplify.com.

export const LEGAL_CONTACT = 'hello@lexamplify.com';
export const LAST_UPDATED = '3 December 2026';

// A paragraph is a string; a bullet list is { list: [..] }.
export const LEGAL_DOCS = {
  privacy: {
    slug: 'privacy',
    title: 'Privacy Policy',
    intro:
      'LexAmplify is an AI practice platform for Indian advocates. We take the confidentiality of your practice seriously — client matters, drafts and documents are the core of your work, and this policy explains exactly what we collect, why, and the control you keep over it. It is written to align with the Digital Personal Data Protection Act, 2023 (DPDP Act) and the Information Technology Act, 2000.',
    sections: [
      {
        id: 'who-we-are',
        heading: '1. Who we are',
        body: [
          'LexAmplify ("LexAmplify", "we", "us", or "the Company") operates the website at lexamplify.com and the application at app.lexamplify.com. We are the data fiduciary in respect of the personal data described in this policy.',
          `For any privacy question, or to reach our Grievance Officer, write to ${LEGAL_CONTACT}. We respond to verified requests within the timelines required under applicable law.`,
        ],
      },
      {
        id: 'what-we-collect',
        heading: '2. Information we collect',
        body: [
          'We collect only what we need to run the service for you:',
          { list: [
            'Account data — your name, email address, phone number, firm or chamber name, and role, provided when you register or are invited to a workspace.',
            'Content you create — matters, client records, drafts, uploaded documents, contracts you submit for analysis, and notes. This is your work product and remains yours.',
            'Usage data — pages visited, features used, approximate timing, and device/browser type, used to keep the service reliable and to improve it.',
            'Technical data — IP address and log data, captured for security, abuse prevention, and audit.',
            'Communications — messages you send us, including demo requests and support queries.',
          ] },
          'We do not sell your personal data, and we do not use your client content or documents to train third-party AI models.',
        ],
      },
      {
        id: 'how-we-use',
        heading: '3. How we use your information',
        body: [
          { list: [
            'To provide the platform — authenticate you, store and display your matters and documents, and run features you invoke (drafting, contract analysis, research).',
            'To process the content you submit through our AI features, which may be sent to our AI processors solely to generate the output you asked for.',
            'To secure the service — detect and prevent fraud, abuse, and unauthorised access, and maintain an audit trail of sensitive actions.',
            'To communicate with you about your account, service changes, and support.',
            'To comply with legal obligations and enforce our Terms of Service.',
          ] },
        ],
      },
      {
        id: 'ai-processing',
        heading: '4. AI processing and your content',
        body: [
          'When you use an AI feature — generating a draft, analysing a contract, or running research — the relevant content is sent to our AI service providers purely to produce your result. We instruct these providers not to retain your content for training and to process it only to return the output.',
          'AI output is a starting point prepared by a tool, not legal advice. You remain the advocate of record and are responsible for reviewing, verifying, and signing off on anything you rely on. See our Terms of Service for the full position.',
        ],
      },
      {
        id: 'sharing',
        heading: '5. When we share information',
        body: [
          'We share personal data only in these limited cases:',
          { list: [
            'Service providers (processors) — hosting, AI, email delivery, and analytics vendors who process data on our behalf under contract and only on our instructions.',
            'Within your workspace — content is visible to members of the same firm/chamber workspace according to the roles and permissions you set.',
            'Legal requirements — where disclosure is required by law, court order, or to protect rights and safety.',
            'Business transfer — if the Company is involved in a merger or acquisition, data may transfer as part of that transaction, subject to this policy.',
          ] },
        ],
      },
      {
        id: 'security',
        heading: '6. How we protect your data',
        body: [
          'We use encryption in transit, access controls, session controls (including the ability to revoke sessions), and an audit log of sensitive actions. Our full technical and organisational measures are described in our Data Handling & Security page.',
        ],
      },
      {
        id: 'retention',
        heading: '7. How long we keep it',
        body: [
          'We retain your account and content for as long as your account is active. When you delete content, or close your account, we delete or anonymise the associated personal data within a reasonable period, except where we must retain it to meet a legal obligation, resolve disputes, or enforce our agreements.',
        ],
      },
      {
        id: 'your-rights',
        heading: '8. Your rights',
        body: [
          'Under the DPDP Act and applicable law, you have the right to access, correct, and erase your personal data, to withdraw consent, and to nominate another person to exercise your rights in the event of death or incapacity. You also have the right to grievance redressal.',
          `To exercise any right, write to ${LEGAL_CONTACT}. We may need to verify your identity before acting.`,
        ],
      },
      {
        id: 'grievance',
        heading: '9. Grievance redressal',
        body: [
          `If you have a complaint about how we handle your data, contact our Grievance Officer at ${LEGAL_CONTACT}. We acknowledge complaints promptly and work to resolve them within the timelines prescribed under the DPDP Act and the IT Rules.`,
        ],
      },
      {
        id: 'changes',
        heading: '10. Changes to this policy',
        body: [
          'We may update this policy as the service evolves or the law changes. We will post the revised version here with a new "last updated" date, and notify you of material changes.',
        ],
      },
    ],
  },

  terms: {
    slug: 'terms',
    title: 'Terms of Service',
    intro:
      'These terms govern your use of LexAmplify. By creating an account or using the platform, you agree to them. Please read the sections on professional responsibility and AI output carefully — they matter for how you use a tool like this in legal practice.',
    sections: [
      {
        id: 'acceptance',
        heading: '1. Acceptance of terms',
        body: [
          'By accessing or using LexAmplify at lexamplify.com or app.lexamplify.com, you agree to be bound by these Terms of Service and our Privacy Policy. If you are using the platform on behalf of a firm or chamber, you confirm you are authorised to bind that organisation.',
        ],
      },
      {
        id: 'eligibility',
        heading: '2. Who may use LexAmplify',
        body: [
          'LexAmplify is built for legal professionals and their teams. You must be at least 18 years old and capable of entering into a binding contract. You are responsible for keeping your login credentials confidential and for all activity under your account.',
        ],
      },
      {
        id: 'the-service',
        heading: '3. The service',
        body: [
          'LexAmplify provides tools for legal drafting, contract review, matter and client management, research, and related practice workflows, including AI-assisted features. We may add, change, or remove features over time to improve the platform.',
        ],
      },
      {
        id: 'ai-output',
        heading: '4. AI output is a tool, not legal advice',
        body: [
          'LexAmplify uses artificial intelligence to assist with drafting, analysis, and research. AI output can be incomplete, inaccurate, or out of date. It is prepared by a tool and is not legal advice, and using the platform does not create a lawyer–client relationship with us.',
          'You remain the legal professional of record. You are solely responsible for reviewing, verifying, and exercising your own professional judgement on anything you produce with the platform before relying on it or filing it. Nothing in LexAmplify substitutes for your independent professional responsibility to your clients and the court.',
        ],
      },
      {
        id: 'your-content',
        heading: '5. Your content and ownership',
        body: [
          'You retain all rights to the content you create and upload — your matters, drafts, documents, and client data. You grant us a limited licence to host, process, and display that content solely to provide the service to you, including sending it to our AI processors to generate the outputs you request.',
          'You are responsible for ensuring you have the right to upload and process the content you put into the platform, including any client data, and for complying with your professional and confidentiality obligations.',
        ],
      },
      {
        id: 'acceptable-use',
        heading: '6. Acceptable use',
        body: [
          'You agree not to:',
          { list: [
            'Use the platform for any unlawful purpose or in violation of professional conduct rules.',
            'Attempt to gain unauthorised access to the platform, other accounts, or our systems.',
            'Reverse engineer, resell, or sublicense the platform except as expressly permitted.',
            'Upload malware, or content that infringes the rights of others.',
            'Overload or disrupt the service, or circumvent usage limits and security controls.',
          ] },
        ],
      },
      {
        id: 'plans-billing',
        heading: '7. Plans and billing',
        body: [
          'Access to certain features depends on your plan. Where paid plans apply, fees, billing cycle, and taxes will be shown to you before you subscribe. Payment terms, refunds, and cancellation are governed by our Refund & Cancellation Policy.',
        ],
      },
      {
        id: 'availability',
        heading: '8. Availability and changes',
        body: [
          'We work to keep LexAmplify available and reliable, but we do not guarantee uninterrupted service. We may perform maintenance, and we may modify or discontinue features with reasonable notice where practical.',
        ],
      },
      {
        id: 'disclaimer',
        heading: '9. Disclaimer of warranties',
        body: [
          'The platform is provided "as is" and "as available". To the maximum extent permitted by law, we disclaim all warranties, express or implied, including fitness for a particular purpose, and we do not warrant that AI output will be accurate, complete, or suitable for any particular matter.',
        ],
      },
      {
        id: 'liability',
        heading: '10. Limitation of liability',
        body: [
          'To the maximum extent permitted by law, LexAmplify will not be liable for any indirect, incidental, or consequential loss, or for loss of profits, data, or goodwill arising from your use of the platform. Our total aggregate liability is limited to the amount you paid us for the service in the twelve months before the event giving rise to the claim.',
        ],
      },
      {
        id: 'termination',
        heading: '11. Suspension and termination',
        body: [
          'You may stop using the platform and close your account at any time. We may suspend or terminate access if you breach these terms, misuse the platform, or where required by law. On termination, the provisions that by their nature should survive — including ownership, disclaimers, and limitation of liability — will survive.',
        ],
      },
      {
        id: 'governing-law',
        heading: '12. Governing law and jurisdiction',
        body: [
          'These terms are governed by the laws of India. The courts of competent jurisdiction in India will have exclusive jurisdiction over any dispute arising out of or in connection with these terms or your use of the platform.',
        ],
      },
      {
        id: 'contact',
        heading: '13. Contact',
        body: [
          `Questions about these terms? Write to ${LEGAL_CONTACT}.`,
        ],
      },
    ],
  },

  'data-handling': {
    slug: 'data-handling',
    title: 'Data Handling & Security',
    intro:
      'Because your work involves privileged client information, we want to be specific about where your data lives and how it is protected. This page describes our technical and organisational security measures.',
    sections: [
      {
        id: 'hosting',
        heading: '1. Where your data is hosted',
        body: [
          'LexAmplify is hosted on infrastructure located in India. Your account data and content are stored in managed databases and document storage with access restricted to the systems that run the service.',
        ],
      },
      {
        id: 'encryption',
        heading: '2. Encryption',
        body: [
          'Data is encrypted in transit using TLS whenever it moves between your browser and our servers, and between our servers and our processors. Credentials are never stored in plain text.',
        ],
      },
      {
        id: 'access-control',
        heading: '3. Access control and authentication',
        body: [
          { list: [
            'Sessions use secure, HttpOnly cookies with cross-site request forgery (CSRF) protection.',
            'Access to your content is scoped to your workspace and governed by the roles and permissions you set for members.',
            'Sensitive accounts can be blocked or suspended, which immediately revokes all active sessions for that account.',
            'Administrative access to production systems is limited to authorised personnel and is logged.',
          ] },
        ],
      },
      {
        id: 'audit',
        heading: '4. Audit trail',
        body: [
          'We maintain an audit log of security-relevant and sensitive actions — sign-ins, document operations, administrative changes — so that activity on your account and workspace can be reviewed.',
        ],
      },
      {
        id: 'ai-handling',
        heading: '5. How AI features handle content',
        body: [
          'When you invoke an AI feature, the necessary content is transmitted to our AI processors solely to generate your result. We instruct our processors not to retain your content for model training. We do not use your client content to train third-party models.',
        ],
      },
      {
        id: 'processors',
        heading: '6. Sub-processors',
        body: [
          'We rely on a small set of vetted service providers for hosting, AI processing, email delivery, and analytics. Each processes data only on our instructions and under contractual confidentiality and security obligations.',
        ],
      },
      {
        id: 'backup',
        heading: '7. Backups and continuity',
        body: [
          'We take regular backups to protect against data loss and to support recovery. Backups are protected with the same access controls as production data.',
        ],
      },
      {
        id: 'incident',
        heading: '8. Incident response',
        body: [
          `If we become aware of a personal data breach that affects you, we will act to contain it and will notify you and the relevant authority as required under the DPDP Act and applicable law. To report a security concern, write to ${LEGAL_CONTACT}.`,
        ],
      },
      {
        id: 'your-controls',
        heading: '9. Controls in your hands',
        body: [
          { list: [
            'Set member roles and permissions to limit who in your workspace sees what.',
            'Delete matters, documents, and drafts you no longer need.',
            'Request export or deletion of your data by contacting us.',
          ] },
        ],
      },
    ],
  },

  refunds: {
    slug: 'refunds',
    title: 'Refund & Cancellation Policy',
    intro:
      'This policy explains how subscriptions, cancellations, and refunds work for paid LexAmplify plans. It applies alongside our Terms of Service.',
    sections: [
      {
        id: 'subscriptions',
        heading: '1. Subscriptions',
        body: [
          'Paid plans are billed in advance for the plan period you select (for example, monthly or annually). Applicable taxes are added as required by law. The price, period, and what is included are shown to you before you subscribe.',
        ],
      },
      {
        id: 'cancellation',
        heading: '2. Cancellation',
        body: [
          'You can cancel your subscription at any time. When you cancel, your plan remains active until the end of the current billing period, and it will not renew after that. You keep access to paid features until the period ends.',
        ],
      },
      {
        id: 'auto-renewal',
        heading: '3. Auto-renewal and UPI AutoPay',
        body: [
          'If you choose UPI AutoPay (a recurring e-mandate) at checkout, you authorise us, through our payment partner PayU, to automatically debit the plan fee from your selected UPI account at the start of each billing period until you cancel.',
          'As required by RBI rules, you will receive a pre-debit notification at least 24 hours before each auto-debit, stating the amount and date. You can cancel auto-renewal at any time before the debit date from the Billing page, and you may also manage or revoke the mandate in your UPI app.',
          'If an auto-debit fails (for example, insufficient balance or a revoked mandate), we may retry within the mandate limits and will notify you; if it cannot be collected, your plan will not renew and access to paid features ends when the current period expires.',
        ],
      },
      {
        id: 'refunds',
        heading: '4. Refunds',
        body: [
          'Subscription fees are generally non-refundable once a billing period has begun, except where required by law. If you believe you were charged in error, or there was a billing mistake on our side, contact us and we will review and correct it.',
          'Where we choose to issue a refund, it is processed to the original payment method within a reasonable period.',
        ],
      },
      {
        id: 'trials',
        heading: '5. Trials and comped access',
        body: [
          'If you are on a free trial or complimentary access, no charge applies for that period. If you do not convert to a paid plan, access to paid features simply ends — there is nothing to cancel or refund.',
        ],
      },
      {
        id: 'changes',
        heading: '6. Plan changes',
        body: [
          'If you upgrade mid-period, the new plan applies going forward and any difference may be charged on a pro-rata basis. If you downgrade, the change usually takes effect at the start of the next billing period.',
        ],
      },
      {
        id: 'contact',
        heading: '7. Contact',
        body: [
          `For any billing, cancellation, or refund question, write to ${LEGAL_CONTACT} and we will help.`,
        ],
      },
    ],
  },
};

// Order used for cross-links at the foot of every legal page.
export const LEGAL_ORDER = ['privacy', 'terms', 'data-handling', 'refunds'];
