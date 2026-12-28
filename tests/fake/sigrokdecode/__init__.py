"""Stand-in for libsigrokdecode's C-implemented ``sigrokdecode`` module.

Tests import this instead of a real libsigrokdecode installation. It offers just
enough of the ``srd.Decoder`` base class for a stacked protocol decoder to run
under pytest, and it fails loudly when a decoder emits something libsigrok
would reject, so a broken annotation shows up as a failing test instead of a
crash in a user's session.
"""

OUTPUT_ANN = 0
OUTPUT_PYTHON = 1
OUTPUT_BINARY = 2
OUTPUT_LOGIC = 3
OUTPUT_META = 4

ANN = 0
PYTHON = 1
BINARY = 2
LOGIC = 3
META = 4

OUTPUT_NAMES = {
    OUTPUT_ANN: 'annotation',
    OUTPUT_PYTHON: 'python',
    OUTPUT_BINARY: 'binary',
    OUTPUT_LOGIC: 'logic',
    OUTPUT_META: 'meta',
}


class SamplerateError(Exception):
    """Raised when a decoder needs a samplerate and none is set."""


class ChannelError(Exception):
    """Raised when a decoder needs a channel that was not supplied."""


class Decoder:
    api_version = 3
    id = ''
    name = ''
    longname = ''
    desc = ''
    license = 'gplv2+'
    inputs = []
    outputs = []
    tags = []
    annotations = ()
    annotation_rows = ()
    binary = ()
    options = {}
    channels = ()
    optional_channels = ()
    decoder_doc = None
    samplerate = 0
    samplenum = 0
    matched = []
    metadata = {}

    def __init__(self):
        self.samplerate = 0
        self.samplenum = 0
        self.matched = []
        self.metadata = {}
        self.options = {}
        # libsigrokdecode applies the default of every declared option, the
        # first entry of its value list, as an attribute of the instance
        # before the decoder runs. A decoder reads ``self.<option_id>``.
        for name, spec in (getattr(type(self), 'options', None) or {}).items():
            setattr(self, name, spec[1][0])

    def has_channel(self, channel):
        return True

    def register(self, output_type, proto_id=None):
        if output_type not in OUTPUT_NAMES:
            raise ValueError('unknown output type %r' % (output_type,))
        registered = self.__dict__.setdefault('registered_outputs', [])
        registered.append((output_type, proto_id))
        return len(registered) - 1

    def put(self, startsample, endsample, output_id, data):
        output_type = self._registered_output(output_id)
        if not isinstance(startsample, int) or not isinstance(endsample, int):
            raise TypeError('put() needs integer sample numbers, got %r..%r'
                            % (startsample, endsample))
        if startsample > endsample:
            raise ValueError('put() startsample %d is after endsample %d'
                             % (startsample, endsample))
        if output_type == OUTPUT_ANN:
            self._check_annotation(data)
        self.__dict__.setdefault('puts', []).append(
            (startsample, endsample, output_id, data))

    def _registered_output(self, output_id):
        registered = self.__dict__.get('registered_outputs', [])
        if not isinstance(output_id, int) or not 0 <= output_id < len(registered):
            raise ValueError('put() with output id %r, but only %d output(s) '
                             'have been registered' % (output_id, len(registered)))
        return registered[output_id][0]

    def _check_annotation(self, data):
        if not isinstance(data, (list, tuple)) or len(data) < 2:
            raise TypeError('annotation data must be [class_id, [text, ...]], '
                            'got %r' % (data,))
        class_id, texts = data[0], data[1]
        declared = len(type(self).annotations)
        if not isinstance(class_id, int) or not 0 <= class_id < declared:
            raise ValueError('annotation class id %r is not one of the %d class(es) '
                             'this decoder declares' % (class_id, declared))
        if isinstance(texts, str) or not isinstance(texts, (list, tuple)) or not texts:
            raise TypeError('annotation %d text must be a non-empty list of '
                            'strings, got %r' % (class_id, texts))
        for text in texts:
            if not isinstance(text, str) or not text:
                raise TypeError('annotation %d text must be non-empty strings, '
                                'got %r' % (class_id, text))
