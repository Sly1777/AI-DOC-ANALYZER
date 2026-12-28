import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Analysis, DocumentService } from './document.service';

describe('DocumentService', () => {
  let service: DocumentService;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
    service = TestBed.inject(DocumentService);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('uploads files one by one, then summarizes all passages together in order', () => {
    let result: Analysis | undefined;
    service.analyze([new File(['a'], 'a.pdf'), new File(['b'], 'b.docx')], 'detailed').subscribe(r => result = r);

    const part = (filename: string) => ({
      document: { filename, units: 1, words: 1 }, chunks: [{ filename, location: '', text: filename }]
    });
    const uploads = http.match('/api/documents');
    expect(uploads.length).toBe(2);
    uploads[1].flush(part('b.docx'));
    uploads[0].flush(part('a.pdf'));

    const req = http.expectOne('/api/summarize');
    expect(req.request.body.tone).toBe('detailed');
    expect(req.request.body.chunks.map((c: { text: string }) => c.text)).toEqual(['a.pdf', 'b.docx']);
    req.flush({ summary: 's', takeaways: ['t'] });
    expect(result?.summary).toBe('s');
    expect(result?.documents.map(d => d.filename)).toEqual(['a.pdf', 'b.docx']);
    expect(result?.chunks.length).toBe(2);
  });

  it('does not ask for a summary when a file cannot be read', () => {
    let failed = false;
    service.analyze([new File(['a'], 'a.pdf')], 'executive').subscribe({ error: () => failed = true });
    http.expectOne('/api/documents').flush({ detail: 'bad' }, { status: 422, statusText: 'x' });
    http.expectNone('/api/summarize');
    expect(failed).toBeTrue();
  });
});
