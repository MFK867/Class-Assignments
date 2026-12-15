"""Narration script for 'From Cloud to Edge: AI in Action', and TTS rendering."""
import json
import sys

SCENES = [
    ("title", "From cloud to edge: AI in action. In the next few minutes, we follow an AI model from the first line of data to the moment it answers a student, and we look at what it costs to get there."),
    ("problem", "Picture a university that wants three AI services. A chatbot that answers student questions at any hour. A system that spots students who may need academic support, so advisors can reach out early. And a tool that tags thousands of scanned library images. Each one needs data, training, the right hardware, reliable serving, constant monitoring, and a budget that holds. And each one raises the same question: where should the computing happen?"),
    ("continuum", "The answer is not one place. Computing runs along a continuum. At one end are phones, laptops and campus kiosks: instant, private, but small. In the middle sits a campus edge server, close to users, and able to keep working if the internet fails. At the far end is the cloud: practically unlimited power, and the easiest to manage, but every request has to travel there and back. Good designs use all three."),
    ("managed", "Development starts in the cloud, on a managed machine learning platform such as Amazon SageMaker, Google Vertex AI, or Azure Machine Learning. The provider runs the infrastructure. The team opens a hosted notebook, prepares data, launches a training job on hardware that exists only while the job runs, tracks every experiment, and stores the result in a model registry. Every model can be traced back to the exact data and code that produced it."),
    ("hardware", "Training needs the right hardware. CPUs handle general work and small models. GPUs run thousands of calculations in parallel, which is ideal for deep learning. TPUs are Google's chips, built purely for matrix maths. For the chatbot, one mid-range GPU is enough: an NVIDIA A10G costs about one dollar an hour. The tabular risk model needs only a CPU, at around nine cents. The most powerful chip is not the most cost-effective. What matters is the cost per useful result."),
    ("mlops", "Before any model reaches students, it passes through an MLOps pipeline. Data is ingested and validated. Features are built. The model is trained and tracked, then evaluated against the current champion on the same test data. It must reach an AUC of at least zero point eight, and beat the model already in production. Then it is registered, and a named person must approve it. Only then is it deployed. If a gate fails, the run stops, and the model is rejected."),
    ("serving", "Now the model is live. A student types a question at a kiosk. The request reaches an API gateway, which checks the student's sign-in, validates the input, and removes personal details. A load balancer passes it to the serving runtime: a container on a GPU that scales from one copy to many as demand rises. The answer streams back with links to official sources. New versions roll out carefully: first in shadow, then to five percent of users, then twenty-five, then everyone. If anything goes wrong, one change rolls back to the previous version."),
    ("drift", "Models do not stay accurate on their own. When the university moved to blended teaching, students logged in less, and online discussion began to matter more. Our monitoring measured this drift with the population stability index. Logins scored over two, far past the alert level of zero point two. The old model scored an AUC of zero point eight two eight on new-term data. After retraining, the new version reached zero point eight seven five, passed every gate, and was approved."),
    ("demo", "We built a working prototype to test these ideas, using only synthetic data. A training script validates the data, trains the model, and compares it with the champion. An approval script records the human sign-off, and the serving API loads only approved models. Bad input is rejected with an error. A request without a key is refused. And in batch mode, the API scored all twenty thousand students in under a quarter of a second."),
    ("timing", "Then we timed it. Running the model inside the device took less than a hundredth of a millisecond. Through the campus edge server, a request took about two milliseconds. Through a simulated cloud link, with forty milliseconds of round trip, it took about forty-six. Almost all of that is network time. Then we cut the link. The cloud call failed. The edge model kept answering. That is why kiosks keep a fallback model on campus, and queue their work until the connection returns."),
    ("cost", "Finally, cost. For one training cycle and one month of serving, running everything on demand and always on comes to about seven hundred and fifty-two dollars. Training on spot capacity, and letting the endpoint scale down at night, brings it to about three hundred and twenty-two dollars: a saving of fifty-seven percent. Almost all of it comes from not paying for idle GPUs. Quantisation, caching, and budgets with alerts cut further. These prices are illustrative, and must be checked before any deployment."),
    ("close", "So the final design is hybrid. Students' devices handle the interface and strip personal details. The campus edge keeps latency low, and the service alive during outages. The cloud trains, governs and serves the heavy models. Managed services, the right hardware, careful serving, MLOps gates and cost controls all work together. From cloud to edge: that is AI in action."),
]

if __name__ == "__main__":
    import numpy as np
    import soundfile as sf
    from kokoro_onnx import Kokoro

    k = Kokoro("/home/claude/tts/kokoro-v1.0.onnx", "/home/claude/tts/voices-v1.0.bin")
    durations = {}
    only = sys.argv[1:]
    for name, text in SCENES:
        if only and name not in only:
            continue
        audio, sr = k.create(text, voice="af_heart", speed=1.0, lang="en-us")
        sf.write(f"/home/claude/video/audio/{name}.wav", audio, sr)
        durations[name] = len(audio) / sr
        print(name, round(durations[name], 2), flush=True)
    if not only:
        json.dump(durations, open("/home/claude/video/audio/durations.json", "w"), indent=1)
