# Applied on each audio service start. Edit these values to keep changes.
{
  "compressorrc" = {
    "sie][Compressor#0" = {
      attack = 10;
      makeup = 4;
      ratio = 2.5;
      release = 150;
      sidechainMode = 1;
      threshold = -22;
    };
  };
  "deepfilternetrc" = {
    "sie][DeepFilterNet#0" = {
      attenuationLimit = 25;
      inputGain = 2;
      minProcessingThreshold = -15;
      postFilterBeta = 0;
    };
  };
  ${(import ../versions).roles.effects.configFile} = {
    "EffectsPipelines" = {
      processAllOutputs = false;
    };
    "StreamInputs" = {
      listenToMic = false;
      listenToMicIncludesOutputEffects = false;
      plugins = "deepfilternet#0,equalizer#0,compressor#0,limiter#0";
      visiblePage = "pluginsPage";
      visiblePlugin = "deepfilternet#0";
    };
    "StreamOutputs" = {
      plugins = "";
      visiblePage = "pluginsPage";
    };
    "Window" = {
      height = 1060;
      visiblePage = "inputPage";
      width = 1299;
    };
  };
  "equalizerrc" = {
    "sie][Equalizer#0" = {
      numBands = 6;
    };
    "sie][Equalizer#0#left" = {
      band0Frequency = 75;
      band0Q = 0.71;
      band0Type = 2;
      band10Type = 0;
      band11Type = 0;
      band12Type = 0;
      band13Type = 0;
      band14Type = 0;
      band15Type = 0;
      band16Type = 0;
      band17Type = 0;
      band18Type = 0;
      band19Type = 0;
      band1Frequency = 250;
      band1Gain = -2.5;
      band1Q = 1;
      band20Type = 0;
      band21Type = 0;
      band22Type = 0;
      band23Type = 0;
      band24Type = 0;
      band25Type = 0;
      band26Type = 0;
      band27Type = 0;
      band28Type = 0;
      band29Type = 0;
      band2Frequency = 500;
      band2Gain = -1;
      band2Q = 1;
      band30Type = 0;
      band31Type = 0;
      band3Frequency = 1500;
      band3Q = 1;
      band4Frequency = 4500;
      band4Gain = -1.5;
      band4Q = 1.2;
      band5Frequency = 8000;
      band5Gain = -1;
      band5Q = 1;
      band6Type = 0;
      band7Type = 0;
      band8Type = 0;
      band9Type = 0;
    };
    "sie][Equalizer#0#right" = {
      band0Frequency = 75;
      band0Q = 0.71;
      band0Type = 2;
      band10Type = 0;
      band11Type = 0;
      band12Type = 0;
      band13Type = 0;
      band14Type = 0;
      band15Type = 0;
      band16Type = 0;
      band17Type = 0;
      band18Type = 0;
      band19Type = 0;
      band1Frequency = 250;
      band1Gain = -2.5;
      band1Q = 1;
      band20Type = 0;
      band21Type = 0;
      band22Type = 0;
      band23Type = 0;
      band24Type = 0;
      band25Type = 0;
      band26Type = 0;
      band27Type = 0;
      band28Type = 0;
      band29Type = 0;
      band2Frequency = 500;
      band2Gain = -1;
      band2Q = 1;
      band30Type = 0;
      band31Type = 0;
      band3Frequency = 1500;
      band3Q = 1;
      band4Frequency = 4500;
      band4Gain = -1.5;
      band4Q = 1.2;
      band5Frequency = 8000;
      band5Gain = -1;
      band5Q = 1;
      band6Type = 0;
      band7Type = 0;
      band8Type = 0;
      band9Type = 0;
    };
  };
  "filterrc" = {
    "sie][Filter#0" = {
      bypass = true;
    };
  };
  "limiterrc" = {
    "sie][Limiter#0" = {
      outputGain = -1;
      release = 20;
      threshold = -1;
    };
  };
}
