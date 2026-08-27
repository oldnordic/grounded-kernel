# Video Transcript: I Let Qwen3.8-27B Code 300 Times… It Built This

- **Source**: [YouTube (u6i7h4VVTNY)](https://www.youtube.com/watch?v=u6i7h4VVTNY)
- **Title**: I Let Qwen3.8-27B Code 300 Times… It Built This
- **Date**: 2026-08-26
- **Model Referenced**: Qwen3.8-27B

---

## Cleaned Transcript

Hey guys, how's it going? So, another video on Guan 3.827B as but this time I am using Ninfa as suggested in the comments. Thank you so much. And the difference here is instead of running this on the Mac as a general purpose assistant, I am opting to specify to run it specifically on Ninfa which is like an inference back end where you load a model and it uses your hardware to the fullest potential that it can.

In this case, it's specialized for the Guan 27 billion parameter and the 35 billion parameter models. Now, obviously we do not have a Guan 3.835 billion. That is Guan 3.6. So, I opted to go for the NF4 format of the model which is around 20 gibs.

Now, if you have a smaller video card, you can opt to get lower quantized versions such as the 17 gib version. But I am assuming that it will just be slightly lower in quality and maybe for different hardware since NF4 is specifically for the Blackwell family. Okay, let's continue. So, this is Ninfa.

You kind of have to install it on Linux. So, if you're using a Windows machine, then you would need to use WSL 2 which is a virtualization inside of Windows. Or you can use Docker. So, I opted to use Docker with virtualization.

Um so, you first you have to install a Linux and then install Docker and build your Docker image. These days, I don't think anyone really needs a tutorial for this because you can just even get the free version of Codex, ask it to do that for you, and it will set everything up for you. Or if you have a local agent, you can also ask your local agent to set up the environment for you. Um so, Ninfar specialized specifically for the 5090, so I'm not going to be running it on the Mac, but I am streaming off the Mac, so that was a bit of a challenge.

the second thing I am going to be using this with instead of just, you know, um some random harness, I'm opting to use it with the Deep Seek harness. So, Deep Seek harness is very new harness that recently came out, and it is like kind of beta right now. But, it is super simple to hook up any model to it. So, all you have to do is go to settings, models, and add your uh provider or custom provider, which in this case is going to be Ninfar, which is on the local network on the 5090 over there, and Deep Seek is installed on the Mac.

So, they're kind of hooked up through Wi-Fi, so it's going to be relatively snappy. Now, I already played with it a bit just to see how well it goes. As you can see at the bottom here, um there is an average of 140 tokens per second, and it's not I saw I did see it go to like around 200 tokens per second, but because we are doing a lot of like creative stuff and my temperature is pretty high, like a one, then it's not going to be hitting MTP all the time. Also, when it's writing out just words, as you can see here, it's definitely not hitting MTP.

So, you're going to have like a hit or miss uh depending on if you're writing code or you're just chatting with it. Obviously, if you're just chatting with it, you probably don't want to use or like it's not There's no benefit in using such high throughput because it's just going to give you like a chat response. And honestly, uh in this last studio, anything like 30 tokens per second is fast enough. Like you can't read that fast.

Um especially for this kind of version. I will show you the speed real time just to see just to show you like how fast it goes. And in this case, um I had a silly request to go ahead and generate a uh quick website off a pelican. So, in this case, it's a pelican.

And um have it iterated on on it. And you can see like you can play with it a bit. There's some stats on pelicans here. Um Yeah, overall, it's it's a very good design um off a website.

Also, I had it run a goal. So, in the in Claude code and other engines, there's something called the goal or a goal seek or a loop. So, what that is is you have an initial prompt and then you can have it go off and continue iterating on that you know prompt until a certain you know end goal. Well, what that does is generally increase the amount of token usage that you're doing.

And normally I've never used that before because I don't normally want to wait like 2 hours for an output. Um I spent or if it's a slower model, it's definitely going to be a lot slower than that. So, I never really had any use for a goal. but because this model is so fast, honestly, I kind of just had it loop around, see what it does.

And the the output is quite shocking and I will show you the difference. Okay. So, there's a another prompt that I would show you more mostly how DeepSeek works. So, the reason that we're using DeepSeek Harness and everybody is saying that, you know, it is so good is because of its context management.

And what that is is let's say you can't fit a million tokens on your device, right? You have limited memory. Then you have to um let's say fit 100 131 or 65 key context. And if the instruction set how to use different tools takes up most of that room, then you're not able to iterate or generate any useful information in the raining remaining space.

So, a good rule of thumb is you need at least, you know, 131 key to tokens limit um or 65k bare minimum. In this case, I have 131. But, I'm going to just show you quickly on what it does. So, in this case, the compaction works like so.

Uh, there is a quick breakdown of the summary. And it tells the next iteration of the model of what to do. So, in this case, it said, "Okay, in the V2 scene of whatever panda, um, I I I think it it was in the in the process and I stopped it. Either way, there is basically uh, explanation of what to do.

And then it resets the context. So, let me just say continue here. And what it then does is goes ahead and generates really quickly its chain of thought. It runs its commands very quickly.

It then continues to think. And then at this point it says, "Well, we have a tool failure, etc." Um, I think we deleted deleted that, PNG. Either way, the point is it continues to iterate on the process pretty quickly. And this is real time how fast it generates tokens at about 164 tokens per second in in this case.

If you were to lower the temperature to about 0.7, it does go up to 200 tokens per second, but I really power capped a power capped my GPU anyway. So, I don't really care too much about how the speed past, you know, 180 tokens per second. Um so, in this case, it goes ahead and continues to iterate on a on a prompt. All right, I've been chatting about this quite long.

Let me go ahead and show you guys while it's generating here. One and this is the pelican model here. So, it's just a pretty fun webpage just explaining what pelicans are, just stats on it, etc. And this was after, I think, six generations.

All right, now let's go ahead and look at the same as our last video, the Croplus Pantheon. And in this case, this output was from a 2.4 trillion parameter model ran locally. It generated about 10 tokens per second. Um so, 10 words per second or so.

It took about an hour to get this output. But, all in all, this is pretty good for one shot. Basically, it's generating a 3D scene all in JavaScript, CSS, um and wrapping in and HTML. So, overall, this is pretty good.

I also had this kind of output generated from um the Qwen 3.8 2.4 trillion online version. And from the online version, this was the output. And again, this is one shot online And it is, you know, much better than the Q1 or basically the quantized compressed version. yeah, it is it is better.

There's more buildings around. There is some There are some issues here with the floor, but either way, this is pretty good. Now, the next one I'm going to show you is actually the Qwen 27 billion parameter one, but it did run in a little loop. So, the main point here is can we approach the level of like the one-shot level outputs from a 27 billion parameter model or a very small model you can fit on any graphics card, almost any graphics card.

Like I have a laptop you can fit it on. and what will take to get to this kind of level of performance? All right, so that's the output. And if you were thinking that this is pretty good, yeah, just remember though, this took about 300 300 attempts.

So, it it kept generating and fixing the stuff uh probably about 300 300 times. And I do want to show you guys, you know, what is currently in this file. So, this file is about 4,000 lines long. what else is it?

It's about 200 kilobytes in size and it's all rendering in HTML, all in the browser. With no external lib libraries. All right, so we can we can quickly go around this Pantheon here. There you can see in the background, we do have buildings as well, but they're kind of like in pretty good orientation.

You can see that there are roads connecting all of them. You can see that we do have hills. We also do have water behind us there. So, if I lower the haze, you will see that we do have water, we do have um this lighthouse there and some other mountains.

We also have wind. So, the wind will affect, I believe, the trees. There are small particle effects. I don't know if you can see that, but there are tiny particle effects.

You will also notice that we do have a bit of like smoke coming off here. And if we zoom in, you can see that there are like people or triangles with a with a head there and they're all moving around. we also, I believe, have different density of people here. We also have rain.

So, if we have rain, then we also have a shader that's more reflective. So, it it basically makes it a bit wet. And we also have a time of day cycle. So, if I if I were just going to put it back to where it was here.

Now, let's look at the time of day. So, you can see we do have shadows here. So, we got the sun there. Now, we're just going to lower it.

And so, the sun is now setting there in the background. We do see that we get stars. And on the other side, uh I believe we do have a moon as well. Yeah.

So, we also have a moon here. Now, we do have clouds that, you know, also move. I think that yeah, they they are affected by the wind. And what else?

Oh, yeah, we do have point lights So, we do have point lights. We got more point lights in the background there. So, if I were to go to one of these cities, I think that's the maximum I can zoom in. But, there's a bunch of like point clouds.

I think that is like a sandstorm or something. And we're back to postcard. I I think that is it. So, So, what I'm going to say now is basically, yes, we can actually get to a level of performance close to if not, you know, beating the one-shot prompts from these massive 5 trillion parameter models like Fable with loops from a 27 billion parameter model that you can run on basically any graphics card.

Now, it will take you longer to get this kind of output because it will have to continue to iterate and improve on the code. But you're basically trading your time for money. Now, unfortunately, I didn't get a chance to get any other kind of examples because I was just basically doing this yesterday and it did have to loop But I will be doing a couple of other examples later, hopefully, uh just to see if it can do other kinds of prompts and how far we can push it on like simple stuff. yeah, let me know.

And again, thank you again for showing me Ninfa. Uh that is a great engine that specializes specifically for quant 3.8 27 billion um for the 5090. And yeah, I'm just going to be using that quite a bit more. hopefully hopefully we get a different version, the 35 billion parameter version, then the speed will be kind of ridiculous.

I think it would be like 700 tokens per second. All right. Well, thanks again.
