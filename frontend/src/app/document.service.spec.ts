import { TestBed } from '@angular/core/testing';
import { HttpClientTestingModule, HttpTestingController } from '@angular/common/http/testing';
import { DocumentService } from './document.service';

describe('DocumentService', () => {
  let service: DocumentService;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({ imports: [HttpClientTestingModule] });
    service = TestBed.inject(DocumentService);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('uploads all files in a single request', () => {
    const a = new File(['a'], 'a.pdf');
    const b = new File(['b'], 'b.docx');

    service.createSession([a, b], 'detailed').subscribe(res => {
      expect(res.sessionId).toBe('abc');
    });

    const req = http.expectOne('/api/sessions');
    expect(req.request.method).toBe('POST');
    const body = req.request.body as FormData;
    expect(body.getAll('files').length).toBe(2);
    expect(body.get('tone')).toBe('detailed');
    req.flush({ sessionId: 'abc', filenames: ['a.pdf', 'b.docx'], documents: [], chunkCount: 2, summary: 's', takeaways: [] });
  });

  it('asks a question within the session', () => {
    service.ask('abc', 'When?').subscribe(res => {
      expect(res.sources[0].location).toBe('p. 4');
    });

    const req = http.expectOne('/api/sessions/abc/ask');
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual({ question: 'When?' });
    req.flush({ answer: 'March [1]', sources: [{ filename: 'r.pdf', location: 'p. 4', quote: 'March' }] });
  });

  it('re-summarizes with the chosen tone', () => {
    service.summarize('abc', 'simplified').subscribe();
    const req = http.expectOne('/api/sessions/abc/summarize');
    expect(req.request.body).toEqual({ tone: 'simplified' });
    req.flush({ summary: 's', takeaways: [] });
  });

  it('deletes the session', () => {
    service.deleteSession('abc').subscribe();
    const req = http.expectOne('/api/sessions/abc');
    expect(req.request.method).toBe('DELETE');
    req.flush(null);
  });
});
