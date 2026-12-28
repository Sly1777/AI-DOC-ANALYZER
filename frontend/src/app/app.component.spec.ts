import { ComponentFixture, TestBed, fakeAsync, tick } from '@angular/core/testing';
import { FormsModule } from '@angular/forms';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { MatIconModule } from '@angular/material/icon';
import { AppComponent } from './app.component';

const RESULT = {
  summary: 'S', takeaways: ['T one is long enough'],
  documents: [{ filename: 'a.pdf', units: 2, words: 460 }],
  chunks: [{ filename: 'a.pdf', location: 'p. 1', text: 'q' }]
};

describe('AppComponent', () => {
  let fixture: ComponentFixture<AppComponent>;
  let component: AppComponent;
  let http: HttpTestingController;
  let el: HTMLElement;

  const choose = (...files: File[]) =>
    component.onFileSelected({ target: { files, value: '' } } as unknown as Event);

  beforeEach(() => {
    TestBed.configureTestingModule({
      declarations: [AppComponent],
      imports: [FormsModule, MatIconModule],
      providers: [provideHttpClient(), provideHttpClientTesting()]
    });
    fixture = TestBed.createComponent(AppComponent);
    component = fixture.componentInstance;
    http = TestBed.inject(HttpTestingController);
    el = fixture.nativeElement;
    fixture.detectChanges();
  });

  afterEach(() => {
    http.verify();
    document.body.classList.remove('dark');
  });

  it('explains the app and links to the policies before any analysis', () => {
    expect(el.textContent).toContain('How it works');
    expect(el.textContent).toContain('never saved on our server');
    expect(el.textContent).toContain('sent to an AI provider');
    expect(el.querySelector('.footer a[href="/privacy.html"]')).not.toBeNull();
    expect(el.querySelector('.footer a[href="/terms.html"]')).not.toBeNull();
  });

  it('toggles the dark theme', () => {
    component.darkMode = false;
    component.toggleTheme();
    expect(document.body.classList.contains('dark')).toBeTrue();
    component.toggleTheme();
    expect(document.body.classList.contains('dark')).toBeFalse();
  });

  it('shows the result and answers a suggested question with its source', () => {
    component.result = RESULT;
    fixture.detectChanges();
    expect(el.textContent).toContain('2 pages');

    component.askSuggested('What are the key points?');
    const req = http.expectOne('/api/ask');
    expect(req.request.body).toEqual({ question: 'What are the key points?', summary: 'S', chunks: RESULT.chunks });
    req.flush({ answer: 'Points [1]', sources: [{ filename: 'a.pdf', location: 'p. 1', quote: 'q' }] });
    fixture.detectChanges();
    expect(component.messages.length).toBe(2);
    expect(el.textContent).toContain('a.pdf, p. 1');
  });

  it('keeps the analysis and explains why when a file is rejected', () => {
    component.result = RESULT;
    choose(new File(['x'], 'virus.exe'));
    expect(component.result).not.toBeNull();
    expect(component.notice).toContain("virus.exe can't be used");
    choose(new File([new Uint8Array(4 * 1024 * 1024 + 1)], 'big.pdf'));
    expect(component.notice).toContain('larger than 4 MB');
    expect(component.selectedFiles.length).toBe(0);
    component.notify('', 0);
  });

  it('closes a message by button or by itself', fakeAsync(() => {
    component.notify('Copied');
    fixture.detectChanges();
    (el.querySelector('.toast button') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(el.querySelector('.toast')).toBeNull();
    component.notify('Again', 1000);
    tick(1000);
    expect(component.notice).toBe('');
    tick(5000);
  }));

  it('labels sheets and pages correctly and estimates reading time', () => {
    expect(component.unitLabel('b.xlsx', 1)).toBe('1 sheet');
    expect(component.unitLabel('a.pdf', 3)).toBe('3 pages');
    component.result = { ...RESULT, documents: [{ filename: 'a', units: 1, words: 2300 }] };
    expect(component.readingMinutes()).toBe(10);
  });
});
