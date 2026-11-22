/** Synthetic, parseable PDFs for end-to-end tests (no real documents or people). */

function escapePdf(text: string): string {
  return text.replace(/\\/g, '\\\\').replace(/\(/g, '\\(').replace(/\)/g, '\\)');
}

/** A valid PDF (xref table, Helvetica) with one positioned text line per entry, one array per page. */
export function textPdf(pages: string[][], fontSize = 11): Buffer {
  const kids = pages.map((_, i) => `${4 + 2 * i} 0 R`).join(' ');
  const objects: string[] = [
    '<</Type/Catalog/Pages 2 0 R>>',
    `<</Type/Pages/Kids[${kids}]/Count ${pages.length}>>`,
    '<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>',
  ];
  pages.forEach((lines, i) => {
    const stream = lines
      .map((line, n) => `BT /F1 ${fontSize} Tf 72 ${750 - n * (fontSize + 6)} Td (${escapePdf(line)}) Tj ET`)
      .join('\n');
    objects.push(`<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 3 0 R>>>>/Contents ${5 + 2 * i} 0 R>>`);
    objects.push(`<</Length ${Buffer.byteLength(stream, 'latin1')}>>stream\n${stream}\nendstream`);
  });
  let out = '%PDF-1.4\n';
  const offsets: number[] = [];
  objects.forEach((body, n) => {
    offsets.push(Buffer.byteLength(out, 'latin1'));
    out += `${n + 1} 0 obj${body}endobj\n`;
  });
  const xref = Buffer.byteLength(out, 'latin1');
  out += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  out += offsets.map((o) => `${String(o).padStart(10, '0')} 00000 n \n`).join('');
  out += `trailer<</Size ${objects.length + 1}/Root 1 0 R>>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(out, 'latin1');
}

export const EXPERIENCE_LETTER = (name: string) =>
  textPdf([[
    'Example Systems Pvt Ltd', 'Date: 12 August 2023', 'Experience Certificate', `Employee Name: ${name}`,
    'Employee ID: EX-1001', 'Designation: Software Engineer', 'Date of Joining: 01-07-2019',
    'Last Working Day: 30-06-2023',
  ]]);

export const PAN_CARD = (name: string) =>
  textPdf([['INCOME TAX DEPARTMENT', 'Permanent Account Number Card', 'PAN: ABCDE1234F', `Name: ${name}`, 'Date of Birth: 12/04/1995']]);

export const DEGREE = (name: string) =>
  textPdf([[
    'Example State University', 'Degree Certificate', `Name of the Candidate: ${name}`,
    'Institution: Example Institute of Technology', 'Degree: Bachelor of Technology', 'Branch: Computer Science',
    'Registration Number: EIT/2015/0042', 'Year of Passing: 2019',
  ]]);

/**
 * An experience letter that differs from what `candidateSubmits` declares: a more senior title and a
 * later joining date. The employer is spelled "Private Limited" (declared: "Pvt Ltd").
 */
export const EXPERIENCE_LETTER_DIFFERENT = (name: string) =>
  textPdf([[
    'Example Systems Private Limited', 'Date: 12 August 2023', 'Experience Certificate', `Employee Name: ${name}`,
    'Employee ID: EX-1001', 'Designation: Senior Software Engineer', 'Date of Joining: 01-09-2019',
    'Last Working Day: 30-06-2023',
  ]]);
